#!/usr/bin/env python3
#
# Copyright (c) 2020 Gareth Palmer <gareth.palmer3@gmail.com>
# This program is free software, distributed under the terms of
# the GNU General Public License Version 2.

import sys
import re
from math import ceil
import traceback

import requests
from flask import Blueprint, Response, request, g as context

from lxml import etree as ElementParser
from lxml.builder import E as ElementBuilder

import config


blueprint = Blueprint("services", __name__)


@blueprint.route("/services")
@blueprint.route("/services/menu")
def services_menu():
    if not context.is_79xx and not request.path.endswith("/services/menu"):
        # 88xx series needs a menu item first
        document = ElementBuilder("CiscoIPPhoneMenu",
            ElementBuilder("MenuItem",
                ElementBuilder("Name", "External Services"),
                ElementBuilder("URL", f"{request.url_root}services/menu")))

        xml = ElementParser.tostring(document, xml_declaration = True, encoding = "UTF-8", pretty_print = True).decode()

        return Response(xml, headers = {
            "Content-Type": "text/xml",
            "Expires": "Thu, 01 Jan 1970 00:00:00 GMT"
        }), 200

    document = ElementBuilder("CiscoIPPhoneMenu",
        ElementBuilder("Title", "Services"),
        ElementBuilder("MenuItem",
            ElementBuilder("Name", "Parked Calls"),
            ElementBuilder("URL", f"{request.url_root}services/parked-calls")))

    if len(config.busy_extensions):
        document.append(ElementBuilder("MenuItem",
            ElementBuilder("Name", "Busy Extensions"),
            ElementBuilder("URL", f"{request.url_root}services/busy-extensions")))

    if len(config.night_mode):
        document.append(ElementBuilder("MenuItem",
            ElementBuilder("Name", "Night Mode"),
            ElementBuilder("URL", f"{request.url_root}services/night-mode")))

    if config.weather_report_latitude is not None and config.weather_report_longitude is not None:
        document.append(ElementBuilder("MenuItem",
            ElementBuilder("Name", "Weather Report"),
            ElementBuilder("URL", f"{request.url_root}services/weather-report")))

    if context.is_79xx:
        document.append(ElementBuilder("Prompt", "Your current options"))

    position = iter(map(str, range(1, 3)))

    document.extend([
        ElementBuilder("SoftKeyItem",
            ElementBuilder("Name", "Exit"),
            ElementBuilder("URL", "Init:Services"),
            ElementBuilder("Position", "3" if context.is_79xx else next(position))),
        ElementBuilder("SoftKeyItem",
            ElementBuilder("Name", "Select" if context.is_79xx else "View"),
            ElementBuilder("URL", "SoftKey:Select"),
            ElementBuilder("Position", "1" if context.is_79xx else next(position)))
    ])

    xml = ElementParser.tostring(document, xml_declaration = True, encoding = "UTF-8", pretty_print = True).decode()

    return Response(xml, headers = {
        "Content-Type": "text/xml",
        "Expires": "Thu, 01 Jan 1970 00:00:00 GMT"
    }), 200


@blueprint.route("/services/parked-calls")
def parked_calls():
    response = context.session.get(config.manager_url, timeout = 5, params = {"Action": "ParkedCalls"})
    response.raise_for_status()

    document = ElementParser.fromstring(response.content)

    if (element := document.find("response/generic[@response=\"Error\"]")) is not None:
        error = element.get("message")

        raise Exception(error)

    calls = []

    for element in document.findall("response/generic[@event=\"ParkedCall\"]"):
        extension = element.get("parkingspace")
        name = element.get("parkeecalleridname", element.get("parkeecalleridnum", "Anonymous"))

        calls.append((extension, name))

    calls.sort(key = lambda call: call[0])

    document = ElementBuilder("CiscoIPPhoneDirectory",
        ElementBuilder("Title", "Parked Calls"))

    for extension, name in calls:
        document.append(ElementBuilder("DirectoryEntry",
            ElementBuilder("Name", name),
            ElementBuilder("Telephone", extension)
        ))

    if context.is_79xx:
        document.append(ElementBuilder("Prompt", "Your current options"))

    position = iter(map(str, range(1, 4)))

    document.extend([
        ElementBuilder("SoftKeyItem",
            ElementBuilder("Name", "Back" if context.is_79xx else "Exit"),
            ElementBuilder("URL", f"{request.url_root}services/menu"),
            ElementBuilder("Position", "3" if context.is_79xx else next(position))),
        ElementBuilder("SoftKeyItem",
            ElementBuilder("Name", "Dial" if context.is_79xx else "Call"),
            ElementBuilder("URL", "SoftKey:Select"),
            ElementBuilder("Position", "1" if context.is_79xx else next(position))),
        ElementBuilder("SoftKeyItem",
            ElementBuilder("Name", "Refresh"),
            ElementBuilder("URL", "SoftKey:Update"),
            ElementBuilder("Position", "2" if context.is_79xx else next(position)))
    ])

    xml = ElementParser.tostring(document, xml_declaration = True, encoding = "UTF-8", pretty_print = True).decode()

    return Response(xml, headers = {
        "Content-Type": "text/xml",
        "Expires": "Thu, 01 Jan 1970 00:00:00 GMT"
    }), 200


@blueprint.route("/services/busy-extensions")
def busy_extensions():
    if not len(config.busy_extensions):
        return Response("No busy extensions", headers = {"Content-Type": "text/plain"}), 404

    response = context.session.get(config.manager_url, timeout = 5, params = {"Action": "SIPPeers"})
    response.raise_for_status()

    document = ElementParser.fromstring(response.content)

    if (element := document.find("response/generic[@response=\"Error\"]")) is not None:
        error = element.get("message")

        raise Exception(error)

    extensions = []

    for element in document.findall("response/generic[@event=\"SIPPeer\"]"):
        extension = element.get("name")

        if extension not in config.busy_extensions:
            continue

        max_calls = int(element.get("maxcalls"))
        ringing = int(element.get("ringing"))
        in_use = int(element.get("inuse"))
        off_hook = int(element.get("offhook"))
        do_not_disturb = element.get("donotdisturb") == "yes"
        call_forward = element.get("callforward")

        if not (off_hook or ringing or in_use or do_not_disturb or len(call_forward)):
            continue

        if in_use + ringing == max_calls:
            device_state = "Busy"
        elif ringing:
            device_state = "Ringing"
        elif in_use or off_hook:
            device_state = "On the phone"
        else:
            device_state = "On hook"

        if do_not_disturb:
            presence_state = "Do not disturb"
        else:
            presence_state = "Available"

        extensions.append((extension, device_state, presence_state, call_forward))

    extensions.sort(key = lambda extension: extension[0])
    pages = ceil(len(extensions) / 10)

    try:
        page = int(request.args.get("page", "1"))

        if page < 1 or page > pages:
            raise ValueError

    except ValueError:
        page = 1

    document = ElementBuilder("CiscoIPPhoneMenu",
        ElementBuilder("Title", "Busy Extensions" + (f" ({page}/{pages})" if pages > 1 else "")))

    for extension, device_state, presence_state, call_forward in extensions[(page - 1) * 10:page * 10]:
        status = []

        if device_state != "On hook":
            status.append(device_state)

        if presence_state != "Available":
            status.append(presence_state)

        if call_forward:
            status.append(f"Forwarded to {call_forward}")

        if not len(status):
            continue

        document.append(ElementBuilder("MenuItem",
            ElementBuilder("Name", f"{extension}: " + ", ".join(status)),
            ElementBuilder("URL", "SoftKey:Update")))

    if context.is_79xx:
        document.append(ElementBuilder("Prompt", "Your current options"))

    position = iter(map(str, range(1, 5)))

    document.extend([
        ElementBuilder("SoftKeyItem",
            ElementBuilder("Name", "Back" if context.is_79xx else "Exit"),
            ElementBuilder("URL", f"{request.url_root}services/menu"),
            ElementBuilder("Position", "3" if context.is_79xx else next(position)),
        ElementBuilder("SoftKeyItem",
            ElementBuilder("Name", "Refresh"),
            ElementBuilder("URL", "SoftKey:Update"),
            ElementBuilder("Position", "1" if context.is_79xx else next(position))))
    ])

    if page < pages:
        document.append(ElementBuilder("SoftKeyItem",
            ElementBuilder("Name", "Next"),
            ElementBuilder("URL", f"{request.url_root}busy-extensions?page={page + 1}"),
            ElementBuilder("Position", "2" if context.is_79xx else next(position))))

    if page > 1:
        document.append(ElementBuilder("SoftKeyItem",
            ElementBuilder("Name", "Previous"),
            ElementBuilder("URL", f"{request.url_root}busy-extensions?page={page - 1}"),
            ElementBuilder("Position", "4" if context.is_79xx else next(position))))

    xml = ElementParser.tostring(document, xml_declaration = True, encoding = "UTF-8", pretty_print = True).decode()

    return Response(xml, headers = {
        "Content-Type": "text/xml",
        "Expires": "Thu, 01 Jan 1970 00:00:00 GMT"
    }), 200


@blueprint.route("/services/night-mode")
@blueprint.route("/services/night-mode/<enabled>")
def night_mode(enabled = None):
    if not len(config.night_mode):
        return Response("No night mode", headers = {"Content-Type": "text/plain"}), 404

    if enabled:
        if enabled not in ("yes", "no"):
            return Response("Invalid enabled", headers = {"Content-Type": "text/plain"}), 500

        response = context.session.get(config.manager_url, timeout = 5, params = {
            "Action": "SetVar",
            "Variable": f"DB({config.night_mode})",
            "Value": enabled
        })
        response.raise_for_status()

        document = ElementParser.fromstring(response.content)

        if (element := document.find("response/generic[@response=\"Error\"]")) is not None:
            error = element.get("message")

            raise Exception(error)

    else:
        response = context.session.get(config.manager_url, timeout = 5, params = {
            "Action": "GetVar",
            "Variable": f"DB({config.night_mode})"
        })
        response.raise_for_status()

        document = ElementParser.fromstring(response.content)

        if (element := document.find("response/generic[@response=\"Error\"]")) is not None:
            error = element.get("message")

            raise Exception(error)

        if (element := document.find("response/generic[@response=\"Success\"]")) is not None:
            enabled = element.get("value")
        else:
            enabled = "no"

    document = ElementBuilder("CiscoIPPhoneText",
        ElementBuilder("Title", "Night Mode"),
        ElementBuilder("Text", "Night mode is " + ("enabled" if enabled == "yes" else "disabled")))

    if context.is_79xx:
        document.append(ElementBuilder("Prompt", "Your current options"))

    position = iter(map(str, range(1, 3)))

    document.extend([
        ElementBuilder("SoftKeyItem",
            ElementBuilder("Name", "Back" if context.is_79xx else "Exit"),
            ElementBuilder("URL", f"{request.url_root}services/menu"),
            ElementBuilder("Position", "3" if context.is_79xx else next(position))),
        ElementBuilder("SoftKeyItem",
            ElementBuilder("Name", "Enable" if enabled == "no" else "Disable"),
            ElementBuilder("URL", f"{request.url_root}services/night-mode/" + ("no" if enabled == "yes" else "yes")),
            ElementBuilder("Position", "1" if context.is_79xx else next(position)))
    ])

    xml = ElementParser.tostring(document, xml_declaration = True, encoding = "UTF-8", pretty_print = True).decode()

    return Response(xml, headers = {
        "Content-Type": "text/xml",
        "Expires": "Thu, 01 Jan 1970 00:00:00 GMT"
    }), 200


@blueprint.route("/services/weather-report")
def weather_report():
    if config.weather_report_latitude is None or config.weather_report_longitude is None:
        return Response("No weather report", headers = {"Content-Type": "text/plain"}), 404

    try:
        response = requests.get("https://api.open-meteo.com/v1/forecast", timeout = 10, params = {
            "latitude": config.weather_report_latitude,
            "longitude": config.weather_report_longitude,
            "timezone": "GMT",
            "temperature_unit": "fahrenheit" if config.weather_report_units != "metric" else "celsius",
            "wind_speed_unit": "mph" if config.weather_report_units != "metric" else "kmh",
            "precipitation_unit": "inch" if config.weather_report_units != "metric" else "mm",
            "daily": "temperature_2m_max,temperature_2m_min",
            "current": "temperature_2m,apparent_temperature,precipitation,precipitation_probability,"
                       "wind_speed_10m,wind_direction_10m,wind_gusts_10m,surface_pressure"
        })
        response.raise_for_status()

    except Exception as error:
        return Response(error, headers = {"Content-Type": "text/plain"}), 500

    forecast = response.json()

    report = "Temperature is {0}{1}".format(
        forecast["current"]["temperature_2m"],
        forecast["current_units"]["temperature_2m"][1:]
    )

    if forecast["current"]["apparent_temperature"] != forecast["current"]["temperature_2m"]:
        report += " (feels like {0}{1})".format(
            forecast["current"]["apparent_temperature"],
            forecast["current_units"]["apparent_temperature"][1:]
        )

    report += " with a low of {0}{1} and a high of {2}{3}.\n\nRainfall is {4}{5}".format(
        forecast["daily"]["temperature_2m_min"][0],
        forecast["daily_units"]["temperature_2m_min"][1:],
        forecast["daily"]["temperature_2m_max"][0],
        forecast["daily_units"]["temperature_2m_max"][1:],
        forecast["current"]["precipitation"],
        forecast["current_units"]["precipitation"]
    )

    if forecast["current"]["precipitation_probability"]:
        report += " with a {0}{1} chance of rain".format(
           forecast["current"]["precipitation_probability"],
           forecast["current_units"]["precipitation_probability"]
       )

    report += " and a pressure of {0}{1}.\n\nWind is {2}{3} from the {4} with gusts of up to {5}{6}.".format(
        forecast["current"]["surface_pressure"],
        forecast["current_units"]["surface_pressure"],
        forecast["current"]["wind_speed_10m"],
        forecast["current_units"]["wind_speed_10m"],
        ["north", "northeast", "east", "southeast",
         "south", "southwest", "west", "northwest"][int((forecast["current"]["wind_direction_10m"] + 22.5) / 45) % 8],
        forecast["current"]["wind_gusts_10m"],
        forecast["current_units"]["wind_gusts_10m"]
    )

    document = ElementBuilder("CiscoIPPhoneText",
        ElementBuilder("Title", "Weather Report"),
        ElementBuilder("Text", report))

    if context.is_79xx:
        document.append(ElementBuilder("Prompt", "Your current options"))

    position = iter(map(str, range(1, 3)))

    document.extend([
        ElementBuilder("SoftKeyItem",
            ElementBuilder("Name", "Back" if context.is_79xx else "Exit"),
            ElementBuilder("URL", f"{request.url_root}services/menu"),
            ElementBuilder("Position", "3" if context.is_79xx else next(position))),
        ElementBuilder("SoftKeyItem",
            ElementBuilder("Name", "Refresh"),
            ElementBuilder("URL", "SoftKey:Update"),
            ElementBuilder("Position", "1" if context.is_79xx else next(position)))
    ])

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
