#!/usr/bin/env python3
#
# Copyright (c) 2026 Gareth Palmer <gareth.palmer3@gmail.com>
# This program is free software, distributed under the terms of
# the GNU General Public License Version 2.

import sys
import re
import traceback
from math import ceil
from datetime import datetime, timezone

import requests
from flask import Blueprint, Response, request, g as context

from lxml import etree as ElementParser
from lxml.builder import E as ElementBuilder

import config


FOLDER_NAMES = ("New", "Old", "Urgent", "Work", "Friends", "Family", "Deleted")
GREETING_NAMES = ("Name", "Unavailable", "Busy", "Temporary")

blueprint = Blueprint("messages", __name__)


@blueprint.route("/messages")
@blueprint.route("/messages/<mailbox>/menu")
def messages_menu(mailbox = None):
    if mailbox is None:
        device_name = request.args.get("name", "")

        if not re.search(r"(?x) ^ SEP [0-9A-F]{12} $", device_name):
            return Response("Invalid device", headers = {"Content-Type": "text/plain"}), 403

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
            return Response("Unknown device", headers = {"Content-Type": "text/plain"}), 404

        mailbox, _ = element.get("mailbox", "").split("@", maxsplit = 1)

        if not len(mailbox):
            return Response("No mailbox", headers = {"Content-Type": "text/plain"}), 404

    if not re.search(r"(?x) ^ [a-zA-Z0-9_-]+ $", mailbox):
        return Response("Invalid mailbox"), 403

    response = context.session.get(config.manager_url, timeout = 5, params = {
        "Action": "VoicemailBoxSummary",
        "Context": "default",
        "Mailbox": mailbox,
        "Folder": "INBOX"
    })
    response.raise_for_status()

    document = ElementParser.fromstring(response.content)

    if (element := document.find("response/generic[@response=\"Error\"]")) is not None:
        error = element.get("message")

        raise Exception(error)

    messages = []

    for element in document.findall("response/generic[@event=\"VoicemailBoxDetail\"]"):
        message = element.get("id")
        messages.append(message)

    messages.sort()

    document = ElementBuilder("CiscoIPPhoneMenu",
        ElementBuilder("Title", "Messages"))

    if len(messages):
        document.append(ElementBuilder("MenuItem",
            ElementBuilder("Name", f"New Messages ({len(messages)})"),
            ElementBuilder("URL", f"{request.url_root}messages/{mailbox}/New/{messages[0]}")))
    else:
        document.append(ElementBuilder("MenuItem",
            ElementBuilder("Name", "Old Messages"),
            ElementBuilder("URL", f"{request.url_root}messages/{mailbox}/Old")))

    document.extend([
        ElementBuilder("MenuItem",
            ElementBuilder("Name", "List Folders"),
            ElementBuilder("URL", f"{request.url_root}messages/{mailbox}")),
        ElementBuilder("MenuItem",
            ElementBuilder("Name", "Change Greetings"),
            ElementBuilder("URL", f"{request.url_root}greetings/{mailbox}")),
        ElementBuilder("MenuItem",
            ElementBuilder("Name", "Call Voicemail"),
            ElementBuilder("URL", "Dial:messages"))
    ])

    if context.is_79xx:
        document.append(ElementBuilder("Prompt", "Your current options"))

    position = iter(map(str, range(1, 3)))

    document.extend([
        ElementBuilder("SoftKeyItem",
            ElementBuilder("Name", "Exit"),
            ElementBuilder("URL", "Init:Messages"),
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


@blueprint.route("/messages/<mailbox>")
def list_folders(mailbox):
    if not re.search(r"(?x) ^ [a-zA-Z0-9_-]+ $", mailbox):
        return Response("Invalid mailbox"), 403

    response = context.session.get(config.manager_url, timeout = 5, params = {
        "Action": "VoicemailBoxSummary",
        "Context": "default",
        "Mailbox": mailbox
    })
    response.raise_for_status()

    document = ElementParser.fromstring(response.content)

    if (element := document.find("response/generic[@response=\"Error\"]")) is not None:
        error = element.get("message")

        raise Exception(error)

    messages = {}

    for element in document.findall("response/generic[@event=\"VoicemailBoxDetail\"]"):
        folder = element.get("folder", "")

        messages.setdefault(folder, 0)
        messages[folder] += 1

    document = ElementBuilder("CiscoIPPhoneMenu",
        ElementBuilder("Title", "Folders"))

    for folder in FOLDER_NAMES:
        document.append(ElementBuilder("MenuItem",
            ElementBuilder("Name", folder + (f" ({messages[folder]})" if folder in messages else "")),
            ElementBuilder("URL", f"{request.url_root}messages/{mailbox}/{folder}")))

    if context.is_79xx:
        document.append(ElementBuilder("Prompt", "Select folder"))

    position = iter(map(str, range(1, 3)))

    # Stupid 88xx series needs Init:Messages instead of URL because it doesn't consider the application menu to be
    # part of messages
    document.extend([
        ElementBuilder("SoftKeyItem",
            ElementBuilder("Name", "Back" if context.is_79xx else "Exit"),
            ElementBuilder("URL", f"{request.url_root}messages/{mailbox}/menu" if context.is_79xx else "Init:Messages"),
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


@blueprint.route("/messages/<mailbox>/<folder>")
def list_messages(mailbox, folder):
    if not re.search(r"(?x) ^ [a-zA-Z0-9_-]+ $", mailbox):
        return Response("Invalid mailbox", headers = {"Content-Type": "text/plain"}), 403

    if folder not in FOLDER_NAMES:
        return Response("Invalid folder", headers = {"Content-Type": "text/plain"}), 403

    response = context.session.get(config.manager_url, timeout = 5, params = {
        "Action": "VoicemailBoxSummary",
        "Context": "default",
        "Mailbox": mailbox,
        "Folder": "INBOX" if folder == "New" else folder
    })
    response.raise_for_status()

    document = ElementParser.fromstring(response.content)

    if (element := document.find("response/generic[@response=\"Error\"]")) is not None:
        error = element.get("message")

        raise Exception(error)

    messages = []

    for element in document.findall("response/generic[@event=\"VoicemailBoxDetail\"]"):
        message = element.get("id")

        if (matches := re.search(r"(?x) ^ \"(?P<name> [^\"]*)\" [ ]+ <(?P<extension> [^>]+)> $", element.get("callerid", ""))):
            name, extension = matches.group("name"), matches.group("extension")
        else:
            name, extension = "", element.get("callerid", "Anonymous")

        date = datetime.strptime(element.get("date", ""), "%a %b %d %I:%M:%S %p UTC %Y")
        date = date.replace(tzinfo = timezone.utc).astimezone().strftime("%H:%M, %d/%m/%Y")

        messages.append((message, name, extension, date))

    messages.sort(key = lambda message: message[0])
    pages = ceil(len(messages) / 20)

    try:
        page = int(request.args.get("page", "1"))

        if page < 1 or page > pages:
            raise ValueError

    except ValueError:
        page = 1

    document = ElementBuilder("CiscoIPPhoneMenu",
        ElementBuilder("Title", f"{folder} Messages" + (f" ({page}/{pages})" if pages > 1 else "")))

    for message, name, extension, date in messages[(page - 1) * 10:page * 10]:
        document.append(ElementBuilder("MenuItem",
            ElementBuilder("Name", (f"{name}, " if name else "") + f"{extension}. {date}"),
            ElementBuilder("URL", f"{request.url_root}messages/{mailbox}/{folder}/{message}")))

    if context.is_79xx:
        document.append(ElementBuilder("Prompt", "Select message"))

    position = iter(map(str, range(1, 5)))

    document.append(ElementBuilder("SoftKeyItem",
        ElementBuilder("Name", "Back" if context.is_79xx else "Exit"),
        ElementBuilder("URL", f"{request.url_root}messages/{mailbox}"),
        ElementBuilder("Position", "3" if context.is_79xx else next(position))))

    if len(messages):
        document.append(ElementBuilder("SoftKeyItem",
            ElementBuilder("Name", "Details"),
            ElementBuilder("URL", "SoftKey:Select"),
            ElementBuilder("Position", "1" if context.is_79xx else next(position))))

    if page < pages:
        document.append(ElementBuilder("SoftKeyItem",
            ElementBuilder("Name", "Next"),
            ElementBuilder("URL", f"{request.url_root}messages/{mailbox}/{folder}?page={page + 1}"),
            ElementBuilder("Position", "2" if context.is_79xx else next(position))))

    if page > 1:
        document.append(ElementBuilder("SoftKeyItem",
            ElementBuilder("Name", "Previous"),
            ElementBuilder("URL", f"{request.url_root}messages/{mailbox}/{folder}?page={page - 1}"),
            ElementBuilder("Position", "4" if context.is_79xx else next(position))))

    xml = ElementParser.tostring(document, xml_declaration = True, encoding = "UTF-8", pretty_print = True).decode()

    return Response(xml, headers = {
        "Content-Type": "text/xml",
        "Expires": "Thu, 01 Jan 1970 00:00:00 GMT"
    }), 200


@blueprint.route("/messages/<mailbox>/<folder>/<message>")
def read_message(mailbox, folder, message):
    if not re.search(r"(?x) ^ [a-zA-Z0-9_-]+ $", mailbox):
        return Response("Invalid mailbox", headers = {"Content-Type": "text/plain"}), 403

    if folder not in FOLDER_NAMES:
        return Response("Invalid folder", headers = {"Content-Type": "text/plain"}), 403

    if not re.search(r"(?x) ^ [0-9]+ - [0-9]+ $", message):
        return Response("Invalid message", headers = {"Content-Type": "text/plain"}), 403

    response = context.session.get(config.manager_url, timeout = 5, params = {
        "Action": "VoicemailBoxSummary",
        "Context": "default",
        "Mailbox": mailbox,
        "Folder": "INBOX" if folder == "New" else folder
    })
    response.raise_for_status()

    document = ElementParser.fromstring(response.content)

    if (element := document.find("response/generic[@response=\"Error\"]")) is not None:
        error = element.get("message")

        raise Exception(error)

    next_message = None
    previous_message = None
    name = None
    extension = None

    for element in document.findall("response/generic[@event=\"VoicemailBoxDetail\"]"):
        target_message = element.get("id")

        if target_message < message:
            previous_message = max(target_message, previous_message or target_message)

        elif target_message == message:
            if (matches := re.search(r"(?x) ^ \"(?P<name> [^\"]*)\" [ ]+ <(?P<extension> [^>]+)> $", element.get("callerid", ""))):
                name, extension = matches.group("name"), matches.group("extension")
            else:
                name, extension = "", element.get("callerid", "Anonymous")

            date = datetime.strptime(element.get("date", ""), "%a %b %d %I:%M:%S %p UTC %Y")
            date = date.replace(tzinfo = timezone.utc).astimezone().strftime("%H:%M, %d/%m/%Y")

            duration = int(element.get("duration", 0))
            duration = f"{duration // 60:02d}:{duration % 60:02d}"

        elif target_message > message:
            next_message = min(target_message, next_message or target_message)

    if not extension:
        return list_messages(mailbox, folder)

    document = ElementBuilder("CiscoIPPhoneText",
        ElementBuilder("Title", "Message"),
        ElementBuilder("Text", "From " + (f"{name}, " if name else "") + f"{extension}.\nRecorded at {date} ({duration})."))

    if context.is_79xx:
        document.append(ElementBuilder("Prompt", "Your current options"))

    position = iter(map(str, range(1, 9)))

    document.extend([
        ElementBuilder("SoftKeyItem",
            ElementBuilder("Name", "Back" if context.is_79xx else "Exit"),
            ElementBuilder("URL", f"{request.url_root}messages/{mailbox}/{folder}"),
            ElementBuilder("Position", "3" if context.is_79xx else next(position))),
        ElementBuilder("SoftKeyItem",
            ElementBuilder("Name", "Play"),
            ElementBuilder("URL", f"Dial:messages-{message}-{extension}"),
            ElementBuilder("Position", "1" if context.is_79xx else next(position))),
        ElementBuilder("SoftKeyItem",
            ElementBuilder("Name", "Delete"),
            ElementBuilder("URL", f"{request.url_root}messages/{mailbox}/{folder}/{message}/delete"),
            ElementBuilder("Position", "2" if context.is_79xx else next(position))),
        ElementBuilder("SoftKeyItem",
            ElementBuilder("Name", "Move"),
            ElementBuilder("URL", f"{request.url_root}messages/{mailbox}/{folder}/{message}/move"),
            ElementBuilder("Position", "4" if context.is_79xx else next(position))),
        ElementBuilder("SoftKeyItem",
            ElementBuilder("Name", "Forward"),
            ElementBuilder("URL", f"{request.url_root}messages/{mailbox}/{folder}/{message}/forward"),
            ElementBuilder("Position", "5" if context.is_79xx else next(position)))
    ])

    if extension != "Anonymous":
        document.append(ElementBuilder("SoftKeyItem",
            ElementBuilder("Name", "Dial" if context.is_79xx else "Call"),
            ElementBuilder("URL", f"Dial:{extension}"),
            ElementBuilder("Position", "6" if context.is_79xx else next(position))))

    if next_message:
        document.append(ElementBuilder("SoftKeyItem",
            ElementBuilder("Name", "Next"),
            ElementBuilder("URL", f"{request.url_root}messages/{mailbox}/{folder}/{next_message}"),
            ElementBuilder("Position", "7" if context.is_79xx else next(position))))

    if previous_message:
        document.append(ElementBuilder("SoftKeyItem",
            ElementBuilder("Name", "Previous"),
            ElementBuilder("URL", f"{request.url_root}messages/{mailbox}/{folder}/{previous_message}"),
            ElementBuilder("Position", "8" if context.is_79xx else next(position))))

    xml = ElementParser.tostring(document, xml_declaration = True, encoding = "UTF-8", pretty_print = True).decode()

    return Response(xml, headers = {
        "Content-Type": "text/xml",
        "Expires": "Thu, 01 Jan 1970 00:00:00 GMT"
    }), 200


@blueprint.route("/messages/<mailbox>/<folder>/<message>/delete")
def delete_message(mailbox, folder, message):
    if not re.search(r"(?x) ^ [a-zA-Z0-9_-]+ $", mailbox):
        return Response("Invalid mailbox", headers = {"Content-Type": "text/plain"}), 403

    if folder not in FOLDER_NAMES:
        return Response("Invalid folder", headers = {"Content-Type": "text/plain"}), 403

    if not re.search(r"(?x) ^ [0-9]+ - [0-9]+ $", message):
        return Response("Invalid message", headers = {"Content-Type": "text/plain"}), 403

    response = context.session.get(config.manager_url, timeout = 5, params = {
        "Action": "VoicemailBoxSummary",
        "Context": "default",
        "Mailbox": mailbox,
        "Folder": "INBOX" if folder == "New" else folder
    })
    response.raise_for_status()

    document = ElementParser.fromstring(response.content)

    if (element := document.find("response/generic[@response=\"Error\"]")) is not None:
        error = element.get("message")

        raise Exception(error)

    next_message = None
    previous_message = None
    found = False

    for element in document.findall("response/generic[@event=\"VoicemailBoxDetail\"]"):
        target_message = element.get("id")

        if target_message < message:
            previous_message = max(target_message, previous_message or target_message)

        elif target_message == message:
            found = True

        elif target_message > message:
            next_message = min(target_message, next_message or target_message)

    if not found and folder != "New":
        return list_messages(mailbox, folder)

    # The message may have been automatically moved to Old when played so try deleting it from there
    response = context.session.get(config.manager_url, timeout = 5, params = {
        "Action": "VoicemailRemove",
        "Context": "default",
        "Mailbox": mailbox,
        "Folder": "Old" if not found else "INBOX" if folder == "New" else folder,
        "ID": message
    })
    response.raise_for_status()

    document = ElementParser.fromstring(response.content)

    if (element := document.find("response/generic[@response=\"Error\"]")) is not None:
        error = element.get("message")

        raise Exception(error)

    document = ElementBuilder("CiscoIPPhoneText",
        ElementBuilder("Title", "Messages"),
        ElementBuilder("Text", "Message deleted."))

    if context.is_79xx:
        document.append(ElementBuilder("Prompt", "Your current options"))

    position = iter(map(str, range(1, 4)))

    document.append(ElementBuilder("SoftKeyItem",
        ElementBuilder("Name", "Back" if context.is_79xx else "Exit"),
        ElementBuilder("URL", f"{request.url_root}messages/{mailbox}/{folder}"),
        ElementBuilder("Position", "3" if context.is_79xx else next(position))))

    if next_message:
        document.append(ElementBuilder("SoftKeyItem",
            ElementBuilder("Name", "Next"),
            ElementBuilder("URL", f"{request.url_root}messages/{mailbox}/{folder}/{next_message}"),
            ElementBuilder("Position", "1" if context.is_79xx else next(position))))

    if previous_message:
        document.append(ElementBuilder("SoftKeyItem",
            ElementBuilder("Name", "Previous"),
            ElementBuilder("URL", f"{request.url_root}messages/{mailbox}/{folder}/{previous_message}"),
            ElementBuilder("Position", "2" if context.is_79xx else next(position))))

    xml = ElementParser.tostring(document, xml_declaration = True, encoding = "UTF-8", pretty_print = True).decode()

    return Response(xml, headers = {
        "Content-Type": "text/xml",
        "Expires": "Thu, 01 Jan 1970 00:00:00 GMT"
    }), 200


@blueprint.route("/messages/<mailbox>/<folder>/<message>/move")
@blueprint.route("/messages/<mailbox>/<folder>/<message>/move/<target_folder>")
def move_message(mailbox, folder, message, target_folder = None):
    if not re.search(r"(?x) ^ [a-zA-Z0-9_-]+ $", mailbox):
        return Response("Invalid mailbox"), 403

    if folder not in FOLDER_NAMES:
        return Response("Invalid folder"), 403

    if not re.search(r"(?x) ^ [0-9]+ - [0-9]+ $", message):
        return Response("Invalid message"), 403

    if target_folder:
        if target_folder not in FOLDER_NAMES:
            return Response("Invalid target folder"), 403

        response = context.session.get(config.manager_url, timeout = 5, params = {
            "Action": "VoicemailBoxSummary",
            "Context": "default",
            "Mailbox": mailbox,
            "Folder": "INBOX" if folder == "New" else folder
        })
        response.raise_for_status()

        document = ElementParser.fromstring(response.content)

        if (element := document.find("response/generic[@response=\"Error\"]")) is not None:
            error = element.get("message")

            raise Exception(error)

        next_message = None
        previous_message = None
        found = False

        for element in document.findall("response/generic[@event=\"VoicemailBoxDetail\"]"):
            target_message = element.get("id")

            if target_message < message:
                previous_message = max(target_message, previous_message or target_message)

            elif target_message == message:
                found = True

            elif target_message > message:
                next_message = min(target_message, next_message or target_message)

        if not found and folder != "New":
            return list_messages(mailbox, folder)

        response = context.session.get(config.manager_url, timeout = 5, params = {
            "Action": "VoicemailMove",
            "Context": "default",
            "Mailbox": mailbox,
            "Folder": "Old" if not found else "INBOX" if folder == "New" else folder,
            "ID": message,
            "ToFolder": "INBOX" if target_folder == "New" else target_folder
        })
        response.raise_for_status()

        document = ElementParser.fromstring(response.content)

        if (element := document.find("response/generic[@response=\"Error\"]")) is not None:
            error = element.get("message")

            raise Exception(error)

        document = ElementBuilder("CiscoIPPhoneText",
            ElementBuilder("Title", "Messages"),
            ElementBuilder("Text", f"Message moved to folder {target_folder}."))

        if context.is_79xx:
            document.append(ElementBuilder("Prompt", "Your current options"))

        position = iter(map(str, range(1, 4)))

        document.append(ElementBuilder("SoftKeyItem",
            ElementBuilder("Name", "Back" if context.is_79xx else "Exit"),
            ElementBuilder("URL", f"{request.url_root}messages/{mailbox}/{folder}"),
            ElementBuilder("Position", "3" if context.is_79xx else next(position))))

        if next_message:
            document.append(ElementBuilder("SoftKeyItem",
                ElementBuilder("Name", "Next"),
                ElementBuilder("URL", f"{request.url_root}messages/{mailbox}/{folder}/{next_message}"),
                ElementBuilder("Position", "1" if context.is_79xx else next(position))))

        if previous_message:
            document.append(ElementBuilder("SoftKeyItem",
                ElementBuilder("Name", "Previous"),
                ElementBuilder("URL", f"{request.url_root}messages/{mailbox}/{folder}/{previous_message}"),
                ElementBuilder("Position", "2" if context.is_79xx else next(position))))

        xml = ElementParser.tostring(document, xml_declaration = True, encoding = "UTF-8", pretty_print = True).decode()

        return Response(xml, headers = {
            "Content-Type": "text/xml",
            "Expires": "Thu, 01 Jan 1970 00:00:00 GMT"
        }), 200

    document = ElementBuilder("CiscoIPPhoneMenu",
        ElementBuilder("Title", "Move Message To"))

    for target_folder in FOLDER_NAMES:
        if folder == target_folder:
            continue

        document.append(ElementBuilder("MenuItem",
            ElementBuilder("Name", target_folder),
            ElementBuilder("URL", f"{request.url_root}messages/{mailbox}/{folder}/{message}/move/{target_folder}")))

    if context.is_79xx:
        document.append(ElementBuilder("Prompt", "Select folder"))

    position = iter(map(str, range(1, 3)))

    document.extend([
        ElementBuilder("SoftKeyItem",
            ElementBuilder("Name", "Back" if context.is_79xx else "Exit"),
            ElementBuilder("URL", f"{request.url_root}messages/{mailbox}/{folder}/{message}"),
            ElementBuilder("Position", "3" if context.is_79xx else next(position))),
        ElementBuilder("SoftKeyItem",
            ElementBuilder("Name", "Select" if context.is_79xx else "Move"),
            ElementBuilder("URL", "SoftKey:Select"),
            ElementBuilder("Position", "1" if context.is_79xx else next(position)))
    ])

    xml = ElementParser.tostring(document, xml_declaration = True, encoding = "UTF-8", pretty_print = True).decode()

    return Response(xml, headers = {
        "Content-Type": "text/xml",
        "Expires": "Thu, 01 Jan 1970 00:00:00 GMT"
    }), 200


@blueprint.route("/messages/<mailbox>/<folder>/<message>/forward")
@blueprint.route("/messages/<mailbox>/<folder>/<message>/forward/<target_mailbox>")
def forward_message(mailbox, folder, message, target_mailbox = None):
    if not re.search(r"(?x) ^ [a-zA-Z0-9_-]+ $", mailbox):
        return Response("Invalid mailbox", headers = {"Content-Type": "text/plain"}), 403

    if folder not in FOLDER_NAMES:
        return Response("Invalid folder", headers = {"Content-Type": "text/plain"}), 403

    if not re.search(r"(?x) ^ [0-9]+ - [0-9]+ $", message):
        return Response("Invalid message", headers = {"Content-Type": "text/plain"}), 403

    if target_mailbox:
        if not re.search(r"(?x) ^ [a-zA-Z0-9_-]+ $", target_mailbox):
            return Response("Invalid target mailbox"), 403

        response = context.session.get(config.manager_url, timeout = 5, params = {
            "Action": "VoicemailBoxSummary",
            "Context": "default",
            "Mailbox": mailbox,
            "Folder": "INBOX" if folder == "New" else folder
        })
        response.raise_for_status()

        document = ElementParser.fromstring(response.content)

        if (element := document.find("response/generic[@response=\"Error\"]")) is not None:
            error = element.get("message")

            raise Exception(error)

        next_message = None
        previous_message = None
        found = False

        for element in document.findall("response/generic[@event=\"VoicemailBoxDetail\"]"):
            target_message = element.get("id")

            if target_message < message:
                previous_message = max(target_message, previous_message or target_message)

            elif target_message == message:
                found = True

            elif target_message > message:
                next_message = min(target_message, next_message or target_message)

        if not found and folder != "New":
            return list_messages(mailbox, folder)

        response = context.session.get(config.manager_url, timeout = 5, params = {
            "Action": "VoicemailForward",
            "Context": "default",
            "Mailbox": mailbox,
            "Folder": "Old" if not found else "INBOX" if folder == "New" else folder,
            "ID": message,
            "ToContext": "default",
            "ToMailbox": target_mailbox,
            "ToFolder": "INBOX"
        })
        response.raise_for_status()

        document = ElementParser.fromstring(response.content)

        if (element := document.find("response/generic[@response=\"Error\"]")) is not None:
            error = element.get("message")

            raise Exception(error)

        document = ElementBuilder("CiscoIPPhoneText",
            ElementBuilder("Title", "Messages"),
            ElementBuilder("Text", f"Message forwarded to mailbox {target_mailbox}."))

        if context.is_79xx:
            document.append(ElementBuilder("Prompt", "Your current options"))

        position = iter(map(str, range(1, 4)))

        document.append(ElementBuilder("SoftKeyItem",
            ElementBuilder("Name", "Back" if context.is_79xx else "Exit"),
            ElementBuilder("URL", f"{request.url_root}messages/{mailbox}/{folder}"),
            ElementBuilder("Position", "3" if context.is_79xx else next(position))))

        if next_message:
            document.append(ElementBuilder("SoftKeyItem",
                ElementBuilder("Name", "Next"),
                ElementBuilder("URL", f"{request.url_root}messages/{mailbox}/{folder}/{next_message}"),
                ElementBuilder("Position", "1" if context.is_79xx else next(position))))

        if previous_message:
            document.append(ElementBuilder("SoftKeyItem",
                ElementBuilder("Name", "Previous"),
                ElementBuilder("URL", f"{request.url_root}messages/{mailbox}/{folder}/{previous_message}"),
                ElementBuilder("Position", "2" if context.is_79xx else next(position))))

        xml = ElementParser.tostring(document, xml_declaration = True, encoding = "UTF-8", pretty_print = True).decode()

        return Response(xml, headers = {
            "Content-Type": "text/xml",
            "Expires": "Thu, 01 Jan 1970 00:00:00 GMT"
        }), 200

    response = context.session.get(config.manager_url, timeout = 5, params = {"Action": "VoicemailUsersList"})
    response.raise_for_status()

    document = ElementParser.fromstring(response.content)

    if (element := document.find("response/generic[@response=\"Error\"]")) is not None:
        error = element.get("message")

        raise Exception(error)

    mailboxes = []

    for element in document.findall("response/generic[@event=\"VoicemailUserEntry\"]"):
        target_mailbox = element.get("voicemailbox")
        name = element.get("fullname", "")

        if target_mailbox == mailbox:
            continue

        mailboxes.append((target_mailbox, name))

    mailboxes.sort(key = lambda mailbox: mailbox[0])
    pages = ceil(len(mailboxes) / 10)

    try:
        page = int(request.args.get("page", "1"))

        if page < 1 or page > pages:
            raise ValueError

    except ValueError:
        page = 1

    document = ElementBuilder("CiscoIPPhoneMenu",
        ElementBuilder("Title", "Forward Message To" + (f" ({page}/{pages})" if pages > 1 else "")))

    for target_mailbox, name in mailboxes[(page - 1) * 10:page * 10]:
        document.append(ElementBuilder("MenuItem",
            ElementBuilder("Name", target_mailbox + (f", {name}" if name else "")),
            ElementBuilder("URL", f"{request.url_root}messages/{mailbox}/{folder}/{message}/forward/{target_mailbox}")))

    if context.is_79xx:
        document.append(ElementBuilder("Prompt", "Select mailbox"))

    position = iter(map(str, range(1, 5)))

    document.extend([
        ElementBuilder("SoftKeyItem",
            ElementBuilder("Name", "Back" if context.is_79xx else "Exit"),
            ElementBuilder("URL", f"{request.url_root}messages/{mailbox}/{folder}/{message}"),
            ElementBuilder("Position", "3" if context.is_79xx else next(position))),
        ElementBuilder("SoftKeyItem",
            ElementBuilder("Name", "Select" if context.is_79xx else "Forward"),
            ElementBuilder("URL", "SoftKey:Select"),
            ElementBuilder("Position", "1" if context.is_79xx else next(position)))
    ])

    if page < pages:
        document.append(ElementBuilder("SoftKeyItem",
            ElementBuilder("Name", "Next"),
            ElementBuilder("URL", f"{request.url_root}messages/{mailbox}/{folder}/{message}/forward?page={page + 1}"),
            ElementBuilder("Position", "2" if context.is_79xx else next(position))))

    if page > 1:
        document.append(ElementBuilder("SoftKeyItem",
            ElementBuilder("Name", "Previous"),
            ElementBuilder("URL", f"{request.url_root}messages/{mailbox}/{folder}/{message}/forward?page={page - 1}"),
            ElementBuilder("Position", "4" if context.is_79xx else next(position))))

    xml = ElementParser.tostring(document, xml_declaration = True, encoding = "UTF-8", pretty_print = True).decode()

    return Response(xml, headers = {
        "Content-Type": "text/xml",
        "Expires": "Thu, 01 Jan 1970 00:00:00 GMT"
    }), 200


@blueprint.route("/greetings/<mailbox>")
def list_greetings(mailbox):
    if not re.search(r"(?x) ^ [a-zA-Z0-9_-]+ $", mailbox):
        return Response("Invalid mailbox", headers = {"Content-Type": "text/plain"}), 403

    document = ElementBuilder("CiscoIPPhoneMenu",
        ElementBuilder("Title", "Greetings"))

    for greeting in GREETING_NAMES:
        document.append(ElementBuilder("MenuItem",
            ElementBuilder("Name", greeting),
            ElementBuilder("URL", request.url_root + "greetings/" + mailbox + "/" + greeting)))

    if context.is_79xx:
        document.append(ElementBuilder("Prompt", "Select greeting"))

    position = iter(map(str, range(1, 3)))

    document.extend([
        ElementBuilder("SoftKeyItem",
            ElementBuilder("Name", "Back" if context.is_79xx else "Exit"),
            ElementBuilder("URL", "SoftKey:Exit" if context.is_79xx else "Init:Messages"),
            ElementBuilder("Position", "3" if context.is_79xx else next(position))),
        ElementBuilder("SoftKeyItem",
            ElementBuilder("Name", "Change"),
            ElementBuilder("URL", "SoftKey:Select"),
            ElementBuilder("Position", "1" if context.is_79xx else next(position)))
    ])

    xml = ElementParser.tostring(document, xml_declaration = True, encoding = "UTF-8", pretty_print = True).decode()

    return Response(xml, headers = {
        "Content-Type": "text/xml",
        "Expires": "Thu, 01 Jan 1970 00:00:00 GMT"
    }), 200


@blueprint.route("/greetings/<mailbox>/<greeting>")
def change_greeting(mailbox, greeting):
    if not re.search(r"(?x) ^ [a-zA-Z0-9_-]+ $", mailbox):
        return Response("Invalid mailbox", headers = {"Content-Type": "text/plain"}), 403

    if not greeting in GREETING_NAMES:
        return Response("Invalid greeting", headers = {"Content-Type": "text/plain"}), 403

    document = ElementBuilder("CiscoIPPhoneText",
        ElementBuilder("Title", f"{greeting} Greeting"),
        ElementBuilder("Text", "Press Play to hear the current greeting.\nPress Record to change the greeting."))

    if context.is_79xx:
        document.append(ElementBuilder("Prompt", "Your current options"))

    position = iter(map(str, range(1, 4)))

    document.extend([
        ElementBuilder("SoftKeyItem",
            ElementBuilder("Name", "Back" if context.is_79xx else "Exit"),
            ElementBuilder("URL", f"{request.url_root}greetings/{mailbox}"),
            ElementBuilder("Position", "3" if context.is_79xx else next(position))),
        ElementBuilder("SoftKeyItem",
            ElementBuilder("Name", "Play"),
            ElementBuilder("URL", f"Dial:greeting-{greeting.lower()}"),
            ElementBuilder("Position", "1" if context.is_79xx else next(position))),
        ElementBuilder("SoftKeyItem",
            ElementBuilder("Name", "Record"),
            ElementBuilder("URL", f"Dial:recgreeting-{greeting.lower()}"),
            ElementBuilder("Position", "2" if context.is_79xx else next(position)))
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
