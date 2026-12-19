FROM python:3.12-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends adb && rm -rf /var/lib/apt/lists/* && useradd -m relay && mkdir /state && chown relay /state && touch /state/.init
RUN pip install --no-cache-dir uiautomator2==3.13.0
COPY relay.py replies.py dialog.py /app/
USER relay
CMD ["python","-Bu","/app/relay.py"]
