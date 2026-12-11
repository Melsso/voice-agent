FROM debian:bookworm-slim

ENV DEBIAN_FRONTEND=noninteractive
ENV DISPLAY=:0

# x11vnc is installed only for `x11vnc -storepasswd`, which writes the VNC
# password file that Xtigervnc reads via -rfbauth.
RUN apt-get update && apt-get install -y --no-install-recommends \
    chromium \
    chromium-sandbox \
    tigervnc-standalone-server \
    x11vnc \
    openbox \
    novnc \
    websockify \
    supervisor \
    x11-utils \
    x11-xkb-utils \
    xkb-data \
    xfonts-base \
    ca-certificates \
    fonts-liberation \
    fonts-noto-color-emoji \
    socat \
    python3 \
    && rm -rf /var/lib/apt/lists/*

# Verify everything supervisord.conf launches, and report all gaps at once.
RUN missing=""; \
    for bin in Xtigervnc xkbcomp openbox xdpyinfo xprop x11vnc websockify socat supervisord python3; do \
        command -v "$bin" >/dev/null 2>&1 || missing="$missing $bin"; \
    done; \
    for path in /usr/lib/chromium/chromium /usr/share/novnc/vnc.html /usr/share/X11/xkb; do \
        [ -e "$path" ] || missing="$missing $path"; \
    done; \
    if [ -n "$missing" ]; then echo "Missing from image:$missing" >&2; exit 1; fi; \
    x11vnc -storepasswd build-check /tmp/build-check.passwd >/dev/null; \
    [ "$(wc -c < /tmp/build-check.passwd)" -ge 8 ]; \
    rm -f /tmp/build-check.passwd

RUN useradd --create-home --shell /bin/bash browser \
    && mkdir -p /home/browser/chrome-profile \
    && mkdir -p /tmp/.X11-unix \
    && chmod 1777 /tmp/.X11-unix \
    && chown -R browser:browser /home/browser

RUN printf "\n#noVNC_control_bar_anchor { display: none !important; }\n" >> /usr/share/novnc/app/styles/base.css

# Serve the viewer for a plain "/" request, so /api/browser/<session>/ needs no file name.
RUN ln -sf vnc.html /usr/share/novnc/index.html

# noVNC reads its settings from the URL query. On first load, set the query
# before noVNC's own code runs. The WebSocket path is derived from the page's
# own URL, so the same image works behind any per-session prefix.
RUN sed -i '/<head>/a\    <script>if (!location.search) history.replaceState(null, "", location.pathname + "?autoconnect=true&resize=remote&path=" + location.pathname.slice(1) + "websockify");</script>' /usr/share/novnc/vnc.html \
    && { grep -Fq 'history.replaceState' /usr/share/novnc/vnc.html \
         || { echo "vnc.html patch did not apply (no <head> line found)" >&2; exit 1; }; }

COPY openbox-rc.xml /etc/openbox/rc.xml
COPY supervisord.conf /etc/supervisor/conf.d/supervisord.conf

EXPOSE 6080 9223

CMD ["/usr/bin/supervisord", "-n", "-c", "/etc/supervisor/conf.d/supervisord.conf"]