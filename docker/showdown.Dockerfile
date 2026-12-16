# Local Pokémon Showdown. The commit is config/showdown.ref.
FROM node:22-bookworm-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates git \
    && rm -rf /var/lib/apt/lists/*

ARG SHOWDOWN_REF=f81cfd08cd6a764e56d90f7a1f137d2a29580c7d
WORKDIR /showdown

RUN git init \
    && git remote add origin https://github.com/smogon/pokemon-showdown.git \
    && git fetch --depth 1 origin "${SHOWDOWN_REF}" \
    && git checkout --force FETCH_HEAD \
    && npm ci --engine-strict \
    && sed -e 's/backdoor = true/backdoor = false/' \
        -e 's/noguestsecurity = false/noguestsecurity = true/' \
        -e 's/nothrottle = false/nothrottle = true/' \
        config/config-example.js > config/config.js \
    && rm -rf .git

EXPOSE 8000
CMD ["node", "pokemon-showdown", "start", "--no-security"]
