import webview


def main() -> None:
    webview.create_window("DevNotes", html="<h1>Build OK</h1>")
    webview.start()


if __name__ == "__main__":
    main()
