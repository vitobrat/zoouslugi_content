ARG WORKER=pi-studio-worker:local
FROM ${WORKER}
COPY materials/rules/ /zoouslugi_ai_rules/
COPY materials/visual-skills/ /home/studio/.agents/skills/
COPY runtime/ /opt/studio/
COPY verify_reference_browser.mjs /app/tests/
RUN test -s /zoouslugi_ai_rules/project_essence.md \
    && test -s /home/studio/.agents/skills/hyperframes/SKILL.md \
    && test -x /opt/studio/scripts/server-auth.sh \
    && echo "a59b341161d8f8d3bef4351763b77f6dcceebeadf0deb23a584b97bb57d07738  content_skills/advertising-creative-ru/references/local-example.jpg" | sha256sum -c -
