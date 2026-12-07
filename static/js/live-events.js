export function watchVisibleEvents(buildUrl, eventName, receive) {
    let source = null;

    function close() {
        source?.close();
        source = null;
    }

    function update() {
        if (document.visibilityState !== "visible") {
            close();
        } else if (!source) {
            const stream = new EventSource(buildUrl());
            source = stream;
            stream.addEventListener(eventName, (event) => {
                if (stream === source) {
                    receive(event, close);
                }
            });
        }
    }

    document.addEventListener("visibilitychange", update);
    window.addEventListener("pagehide", close);
    window.addEventListener("pageshow", update);
    update();
}
