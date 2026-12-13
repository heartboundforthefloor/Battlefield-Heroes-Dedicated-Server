# Battlefield Heroes dedicated server + Blaze/Magma in one container.
# No game files in the image: the game, the Blaze/Magma repo and the data volume are mounted at run time
# (see docker-compose.yml and docker/README.md).
FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive
RUN dpkg --add-architecture i386 && apt-get update && apt-get install -y --no-install-recommends \
      python3 ca-certificates curl wget unzip xvfb xauth procps iproute2 \
      libgl1 libgl1:i386 libvulkan1 libvulkan1:i386 mesa-vulkan-drivers mesa-vulkan-drivers:i386 \
      libc6:i386 libfreetype6:i386 \
    && rm -rf /var/lib/apt/lists/*

# Proton refuses to run as root: run everything as user bfh (uid 1000)
RUN userdel -r ubuntu 2>/dev/null || true; useradd -m -u 1000 -s /bin/bash bfh
USER bfh
ENV HOME=/home/bfh BFH_HOME=/home/bfh/bfh BFH_GAME=/game BFH_BACKEND=/backend \
    DISPLAY=:99 PROTON_USE_WINED3D=1

# umu-run (zipapp) where bfhenv.sh looks for it
ARG UMU_VERSION=1.4.4
RUN mkdir -p $BFH_HOME/tools && cd $BFH_HOME/tools \
 && curl -fsSL -o umu.tar https://github.com/Open-Wine-Components/umu-launcher/releases/download/${UMU_VERSION}/umu-launcher-${UMU_VERSION}-zipapp.tar \
 && tar -xf umu.tar && rm umu.tar

COPY --chown=bfh:bfh . /srv/dedi
WORKDIR /srv/dedi
EXPOSE 42127/tcp 10041/tcp 8080/tcp 3658/tcp 18568/udp
ENTRYPOINT ["bash", "docker/entrypoint.sh"]
