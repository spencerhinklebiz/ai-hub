"""What's what on a show Mac. Names are matched in lower case against the app (or process) name.

show        the apps the show runs on: protected, never slowed or paused
critical    macOS itself (window server, audio, networking...): never touched
background  background work that can wait until after the show (indexing, photo analysis, cloud sync,
            updates, backups): moved to the efficiency cores while show mode is on
everything else is an "app": shown with its usage; you choose what may be moved or paused
"""
from __future__ import annotations

import re

SHOW = {
    "Resolume": ("resolume",),
    "Lightkey": ("lightkey",),
    "Lyric Visualizer": ("lyric visualizer", "lyricviz"),
    "Room Visuals": ("room visuals", "roomviz"),
    "NDI": ("ndi", "newtek"),
    "QLab": ("qlab",),
    "Ableton Live": ("ableton",),
    "OBS": ("obs",),
    "ProPresenter": ("propresenter",),
    "MadMapper": ("madmapper",),
    "TouchDesigner": ("touchdesigner",),
    "Millumin": ("millumin",),
    "VDMX": ("vdmx",),
    "Mitti": ("mitti",),
}

CRITICAL = {
    "kernel_task", "launchd", "windowserver", "loginwindow", "dock", "finder", "systemuiserver", "controlcenter",
    "coreaudiod", "audioclocksyncd", "audiomxd", "coremediaio", "vdcassistant", "appleh13camerad",
    "hidd", "bluetoothd", "airportd", "wifid", "mdnsresponder", "configd", "powerd", "thermalmonitord",
    "opendirectoryd", "securityd", "trustd", "logd", "notifyd", "distnoted", "cfprefsd", "usbd", "runningboardd",
    "tccd", "syslogd", "fseventsd", "diskarbitrationd", "kextd", "watchdogd", "corebrightnessd", "displaypolicyd",
    "symptomsd", "nehelper", "networkserviceproxy", "usernoted", "universalaccessd", "talagentd", "sharingd",
    "coreservicesd", "lsd", "secd", "keychain", "midiserver", "com.apple.midiserver", "audio midi setup",
    "terminal", "iterm2", "showmac", "caffeinate",
}

BACKGROUND = {
    # Spotlight indexing
    "mds", "mds_stores", "mdworker", "mdworker_shared", "mdsync", "corespotlightd", "spotlightknowledged",
    # Photos and media analysis
    "photoanalysisd", "mediaanalysisd", "photolibraryd", "cloudphotod", "assetsd",
    # iCloud and other sync
    "bird", "cloudd", "fileproviderd", "nsurlsessiond", "dropbox", "google drive", "onedrive", "box",
    "creative cloud", "adobe desktop service", "cclibrary", "coresync", "adobeipcbroker", "adobe crash handler",
    # updates, backups, telemetry, learning
    "softwareupdated", "softwareupdate", "appstoreagent", "commerce", "mobileassetd", "backupd", "backupd-helper",
    "microsoft autoupdate", "googlesoftwareupdate", "googleupdater", "keystone", "analyticsd", "reportcrash",
    "suggestd", "knowledge-agent", "triald", "siriknowledged", "biomesyncd", "duetexpertd", "intelligenceplatformd",
    "spotlight", "xprotect", "xprotectservice", "mrt",
}


def show_name(app: str) -> str | None:
    a = app.lower()
    for name, keys in SHOW.items():  # whole words: "obs" is OBS, not Obsidian
        if any(re.search(r"(^|[^a-z])" + re.escape(k) + r"($|[^a-z])", a) for k in keys):
            return name
    return None


def classify(app: str, proc: str = "", extra_show=(), extra_background=()) -> str:
    a, p = app.lower(), proc.lower()
    if show_name(app) or any(x.lower() in a for x in extra_show):
        return "show"
    if a in CRITICAL or p in CRITICAL:
        return "critical"
    if a in BACKGROUND or p in BACKGROUND or any(x.lower() == a for x in extra_background):
        return "background"
    return "app"
