from setuptools import setup

APP = ["app/main.py"]
DATA_FILES = [
    (
        "resources",
        [
            "app/resources/loading.html",
            "app/resources/error.html",
            "app/resources/docker-compose.yml",
        ],
    )
]
OPTIONS = {
    "argv_emulation": False,
    "packages": ["webview"],
    "includes": ["objc", "Foundation", "AppKit", "WebKit"],
    "plist": {
        "CFBundleName": "DevNotes",
        "CFBundleDisplayName": "DevNotes",
        "CFBundleIdentifier": "com.al3ks9.devnotes",
        "CFBundleShortVersionString": "1.0.0",
        "LSMultipleInstancesProhibited": True,
        "NSHighResolutionCapable": True,
    },
}

setup(
    app=APP,
    data_files=DATA_FILES,
    options={"py2app": OPTIONS},
    setup_requires=["py2app"],
)
