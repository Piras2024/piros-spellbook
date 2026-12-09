FROM docker.io/sbx/opencode:latest
COPY --chmod=0755 generate-commands.sh /usr/local/bin/generate-commands.sh
COPY --chown=1000:1000 files/plugins/ava-usage /home/agent/.config/opencode/plugins/ava-usage
COPY --chown=1000:1000 files/plugins/ava-brand /home/agent/.config/opencode/plugins/ava-brand
