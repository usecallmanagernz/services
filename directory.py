#!/usr/bin/env python3
#
# Copyright (c) 2020 Gareth Palmer <gareth.palmer3@gmail.com>
# This program is free software, distributed under the terms of
# the GNU General Public License Version 2.

import sys
import re
import traceback
from math import ceil

import requests
from flask import Blueprint, Response, request, g as context

from lxml import etree as ElementParser
from lxml.builder import E as ElementBuilder

import config


blueprint = Blueprint("directory", __name__)


@blueprint.route("/directory")
@blueprint.route("/directory/menu")
def directory_menu():
    if context.is_79xx and not request.path.endswith("/directory/menu"):
        # 79xx series needs a menu item first
        document = ElementBuilder("CiscoIPPhoneMenu",
            ElementBuilder("MenuItem",
                ElementBuilder("Name", "Local Directory"),
                ElementBuilder("URL", f"{request.url_root}directory/menu")))

        xml = ElementParser.tostring(document, xml_declaration = True, encoding = "UTF-8", pretty_print = True).decode()

        return Response(xml, headers = {
            "Content-Type": "text/xml",
            "Expires": "Thu, 01 Jan 1970 00:00:00 GMT"
        }), 200

    document = ElementBuilder("CiscoIPPhoneMenu",
        ElementBuilder("Title", "Local Directory" if context.is_79xx else "Contacts"))

    for index in ["1", "2ABC", "3DEF", "4GHI", "5JKL", "6MNO", "7PRQS", "8TUV", "9WXYZ", "0"]:
        document.append(ElementBuilder("MenuItem",
            ElementBuilder("Name", index),
            ElementBuilder("URL", f"{request.url_root}directory/{index}")))

    if context.is_79xx:
        document.append(ElementBuilder("Prompt", "Your current options"))

    document.extend([
        ElementBuilder("SoftKeyItem",
            ElementBuilder("Name", "Exit"),
            ElementBuilder("URL", "Init:Directories"),
            ElementBuilder("Position", "3" if context.is_79xx else "1")),
        ElementBuilder("SoftKeyItem",
            ElementBuilder("Name", "Select" if context.is_79xx else "View"),
            ElementBuilder("URL", "SoftKey:Select"),
            ElementBuilder("Position", "1" if context.is_79xx else "2")),
        ElementBuilder("SoftKeyItem",
            ElementBuilder("Name", "Help"),
            ElementBuilder("URL", f"{request.url_root}directory/help"),
            ElementBuilder("Position", "2" if context.is_79xx else "3"))
    ])

    xml = ElementParser.tostring(document, xml_declaration = True, encoding = "UTF-8", pretty_print = True).decode()

    return Response(xml, headers = {
        "Content-Type": "text/xml",
        "Expires": "Thu, 01 Jan 1970 00:00:00 GMT"
    }), 200


@blueprint.route("/directory/<index>")
def list_mailboxes(index):
    if not re.search(r"(?x) ^ [A-Z0-9]+ $", index):
        return directory_menu()

    response = context.session.get(config.manager_url, timeout = 5, params = {"Action": "VoicemailUsersList"})
    response.raise_for_status()

    document = ElementParser.fromstring(response.content)

    if (element := document.find("response/generic[@response=\"Error\"]")) is not None:
        error = element.get("message")

        raise Exception(error)

    mailboxes = []

    for element in document.findall("response/generic[@event=\"VoicemailUserEntry\"]"):
        mailbox = element.get("voicemailbox")
        name = element.get("fullname", "")

        if not len(name) or name[0].upper() not in index:
            continue

        mailboxes.append((mailbox, name))

    mailboxes.sort(key = lambda mailbox: mailbox[1])
    pages = ceil(len(mailboxes) / 10)

    try:
        page = int(request.args.get("page", "1"))

        if page < 1 or page > pages:
            raise ValueError

    except ValueError:
        page = 1

    document = ElementBuilder("CiscoIPPhoneDirectory",
        ElementBuilder("Title", index + (f" ({page}/{pages})" if pages > 1 else "")))

    for mailbox, name in mailboxes[(page - 1) * 10:page * 10]:
        document.append(ElementBuilder("DirectoryEntry",
            ElementBuilder("Name", name),
            ElementBuilder("Telephone", mailbox)
        ))

    if context.is_79xx:
        document.append(ElementBuilder("Prompt", "Your current options"))

    position = iter(map(str, range(1, 5)))

    document.append(ElementBuilder("SoftKeyItem",
        ElementBuilder("Name", "Back" if context.is_79xx else "Exit"),
        ElementBuilder("URL", f"{request.url_root}directory/menu" if context.is_79xx else "Init:Directories"),
        ElementBuilder("Position", "3" if context.is_79xx else next(position))))

    document.append(ElementBuilder("SoftKeyItem",
        ElementBuilder("Name", "Dial" if context.is_79xx else "Call"),
        ElementBuilder("URL", "SoftKey:Select"),
        ElementBuilder("Position", "1" if context.is_79xx else next(position))))

    if page < pages:
        document.append(ElementBuilder("SoftKeyItem",
            ElementBuilder("Name", "Next"),
            ElementBuilder("URL", f"{request.url_root}directory/{index}?page={page + 1}"),
            ElementBuilder("Position", "2" if context.is_79xx else next(position))))

    if page > 1:
        document.append(ElementBuilder("SoftKeyItem",
            ElementBuilder("Name", "Previous"),
            ElementBuilder("URL", f"{request.url_root}directory/{index}?page={page - 1}"),
            ElementBuilder("Position", "4" if context.is_79xx else next(position))))

    xml = ElementParser.tostring(document, xml_declaration = True, encoding = "UTF-8", pretty_print = True).decode()

    return Response(xml, headers = {
        "Content-Type": "text/xml",
        "Expires": "Thu, 01 Jan 1970 00:00:00 GMT"
    }), 200


@blueprint.route("/directory/help")
def help_message():
    document = ElementBuilder("CiscoIPPhoneText",
        ElementBuilder("Title", "How To Use"),
        ElementBuilder("Text", "Use the keypad or navigation key to select the first letter of the person's name."))

    if context.is_79xx:
        document.append(ElementBuilder("Prompt", "Your current options"))

    document.append(ElementBuilder("SoftKeyItem",
        ElementBuilder("Name", "Back" if context.is_79xx else "Exit"),
        ElementBuilder("URL", f"{request.url_root}directory/menu"),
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
