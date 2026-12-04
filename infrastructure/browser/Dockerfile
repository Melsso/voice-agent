
FROM debian:bookworm-slim

ENV DEBIAN_FRONTEND=noninteractive
ENV DISPLAY=:0

RUN apt-get update && apt-get install -y --no-install-recommends \
    chromium \
    chromium-sandbox \
    xvfb \
    x11vnc \
    novnc \
    websockify \
    supervisor \
    x11-utils \
    ca-certificates \
    fonts-liberation \
    fonts-noto-color-emoji \
    socat \
    python3 \
    && rm -rf /var/lib/apt/lists/*

RUN useradd --create-home --shell /bin/bash browser \
    && mkdir -p /home/browser/chrome-profile \
    && mkdir -p /tmp/.X11-unix \
    && chmod 1777 /tmp/.X11-unix \
    && chown -R browser:browser /home/browser

RUN printf "\n#noVNC_control_bar_anchor { display: none !important; }\n" >> /usr/share/novnc/app/styles/base.css

RUN sed -i "s|UI.initSetting('path', 'websockify');|UI.initSetting('path', 'browser/websockify');|" /usr/share/novnc/app/ui.js \
    && grep -Fq "UI.initSetting('path', 'browser/websockify');" /usr/share/novnc/app/ui.js

RUN sed -i '/<head>/a\    <meta name="novnc-autoconnect" content="true">' /usr/share/novnc/vnc.html

COPY supervisord.conf /etc/supervisor/conf.d/supervisord.conf

EXPOSE 6080 9223

CMD ["/usr/bin/supervisord", "-n", "-c", "/etc/supervisor/conf.d/supervisord.conf"]
