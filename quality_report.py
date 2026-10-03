#!/usr/bin/env python3
#
# Copyright (c) 2025 Gareth Palmer <gareth.palmer3@gmail.com>
# This program is free software, distributed under the terms of
# the GNU General Public License Version 2.

import sys
import re
import traceback
from datetime import datetime
import json

import requests
from flask import Blueprint, Response, request, g as context

from lxml import etree as ElementParser
from lxml.builder import E as ElementBuilder

import config


blueprint = Blueprint("quality_report", __name__)


REPORT_REASONS = [
    "I could not hear them",
    "They could not hear me",
    "Audio had echo",
    "Audio had crackling",
    "Audio sounded underwater",
    "Other issue (unspecified)",
]


@blueprint.route("/quality-report")
@blueprint.route("/quality-report/<reason>")
def quality_report(reason = None):
    device_name = request.args.get("name", "")

    if not re.search(r"(?x) ^ SEP [0-9A-F]{12} $", device_name):
        return Response("Invalid device", headers = {"Content-Type": "text/plain"}), 403

    if reason is None:

        document = ElementBuilder("CiscoIPPhoneMenu",
            ElementBuilder("Title", "Quality Report"))

        for reason in range(0, len(REPORT_REASONS)):
            document.append(ElementBuilder("MenuItem",
                ElementBuilder("Name", REPORT_REASONS[reason]),
                ElementBuilder("URL", f"{request.url_root}quality-report/{reason}?name={device_name}")))

        if context.is_79xx:
            document.append(ElementBuilder("Prompt", "Select reason"))

        document.append(ElementBuilder("SoftKeyItem",
            ElementBuilder("Name", "Exit"),
            ElementBuilder("URL", "SoftKey:Exit"),
            ElementBuilder("Position", "3" if context.is_79xx else "1")))

        document.append(ElementBuilder("SoftKeyItem",
            ElementBuilder("Name", "Send"),
            ElementBuilder("URL", "SoftKey:Select"),
            ElementBuilder("Position", "1" if context.is_79xx else "2")))

        xml = ElementParser.tostring(document, xml_declaration = True, encoding = "UTF-8", pretty_print = True).decode()

        return Response(xml, headers = {
            "Content-Type": "text/xml",
            "Expires": "Thu, 01 Jan 1970 00:00:00 GMT"
        }), 200

    try:
        reason = int(reason)

        if reason < 0 or reason > len(REPORT_REASONS) - 1:
            raise ValueError

    except ValueError:
        return Response("Invalid reason", headers = {"Content-Type": "text/plain"}), 403

    response = context.session.get(config.manager_url, timeout = 5, params = {
        "Action": "SIPShowPeer",
        "DeviceName": device_name
    })
    response.raise_for_status()

    document = ElementParser.fromstring(response.content)

    if (element := document.find("response/generic[@response=\"Error\"]")) is not None:
        error = element.get("message")

        raise Exception(error)

    if (element := document.find("response/generic[@response=\"Success\"]")) is None:
        return Response("Device not found", headers = {"Content-Type": "text/plain"}), 404

    ip_address = element.get("ipaddress")
    status = element.get("status")

    audio_rtp_rx = element.get("audiortprxstat")
    audio_rtp_tx = element.get("audiortptxstat")

    video_rtp_rx = element.get("videortprxstat")
    video_rtp_tx = element.get("videortptxstat")

    with open(f"{config.reports_dir}/qrt-{device_name}.json", "a", encoding = "utf-8") as file:
        file.write(json.dumps({
            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "ip_address": ip_address,
            "status": status,
            "reason": REPORT_REASONS[reason],
            "audio_rtp": {"rx": audio_rtp_rx, "tx": audio_rtp_tx},
            "video_rtp": {"rx": video_rtp_rx, "tx": video_rtp_tx}
        }) + "\n")

    document = ElementBuilder("CiscoIPPhoneText",
        ElementBuilder("Title", "Quality Report"),
        ElementBuilder("Text", f"{REPORT_REASONS[reason]} has been reported."))

    if context.is_79xx:
        document.append(ElementBuilder("Prompt", "Your current options</Prompt>"))

    document.append(ElementBuilder("SoftKeyItem",
        ElementBuilder("Name", "Exit"),
        ElementBuilder("URL", "SoftKey:Exit"),
        ElementBuilder("Position", "3" if context.is_79xx else "1")))

    xml = ElementParser.tostring(document, xml_declaration = True, encoding = "UTF-8", pretty_print = True).decode()

    return Response(xml, headers = {
        "Content-Type": "text/xml",
        "Expires": "Thu, 01 Jan 1970 00:00:00 GMT"
    }), 200


@blueprint.before_request
def before_request():
    context.session = requests.Session()

    response = context.session.get(config.manager_url, timeout = 5, params = {
        "Action": "Login",
        "Username": config.manager_username,
        "Secret": config.manager_secret
    })
    response.raise_for_status()

    context.is_79xx = re.search(r"(?x) ^ CP-79", request.headers.get("X-CiscoIPPhoneModelName", ""))


@blueprint.teardown_request
def teardown_request(exception = None):
    if not exception and "mansession_id" in context.session.cookies:
        context.session.get(config.manager_url, timeout = 5, params = {"Action": "Logoff"})


@blueprint.errorhandler(Exception)
def error_handler(error):
    traceback.print_exc(file = sys.stderr)

    return Response(str(error), headers = {"Content-Type": "text/plain"}), 500
