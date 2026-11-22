FROM python:3.12-slim AS build
WORKDIR /src
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip wheel --no-cache-dir --no-deps --wheel-dir /wheels .

FROM python:3.12-slim
LABEL org.opencontainers.image.source="https://github.com/teamscolah/kinlink" \
      org.opencontainers.image.description="Find the same person across social protection programmes" \
      org.opencontainers.image.licenses="Apache-2.0"
COPY --from=build /wheels /wheels
RUN pip install --no-cache-dir "$(ls /wheels/kinlink-*.whl)[mysql,mongodb]" \
 && rm -rf /wheels \
 && useradd --create-home --uid 1000 kinlink
USER kinlink
WORKDIR /work
EXPOSE 8000
ENTRYPOINT ["kinlink"]
CMD ["--help"]
