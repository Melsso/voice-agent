
FROM debian:bookworm-slim

ENV DEBIAN_FRONTEND=noninteractive
ENV DISPLAY=:0

RUN apt-get update && apt-get install -y --no-install-recommends \
    chromium \
    chromium-sandbox \
    xvfb \
    xfce4 \
    xfce4-terminal \
    dbus-x11 \
    x11vnc \
    novnc \
    websockify \
    supervisor \
    x11-utils \
    ca-certificates \
    fonts-liberation \
    fonts-noto-color-emoji \
    socat \
    && rm -rf /var/lib/apt/lists/*

RUN useradd --create-home --shell /bin/bash browser \
    && mkdir -p /home/browser/chrome-profile \
    && mkdir -p /home/browser/.config \
    && mkdir -p /home/browser/.cache \
    && mkdir -p /tmp/.X11-unix \
    && chmod 1777 /tmp/.X11-unix \
    && chown -R browser:browser /home/browser

COPY supervisord.conf /etc/supervisor/conf.d/supervisord.conf

EXPOSE 6080 9223

CMD ["/usr/bin/supervisord", "-n", "-c", "/etc/supervisor/conf.d/supervisord.conf"]
