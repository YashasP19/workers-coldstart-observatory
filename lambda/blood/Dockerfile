# Builds the Lambda bootstrap on Amazon Linux 2023 (arm64) with a pinned Blood release.
FROM public.ecr.aws/amazonlinux/amazonlinux:2023 AS build
RUN dnf -q -y install clang18 lld18 git tar gzip && ln -sf "$(command -v clang-18)" /usr/local/bin/clang
ADD --checksum=sha256:657610f36a2c0b04148a651f2f1308f58ef304e11f2991a4b7e0ad2207db1bce \
    https://github.com/anomalyco/blood/releases/download/v0.0.28/blood-0.0.28-linux-arm64.tar.gz /tmp/blood.tgz
RUN mkdir /opt/blood && tar -xzf /tmp/blood.tgz -C /opt/blood && rm /tmp/blood.tgz
ENV PATH=/opt/blood:$PATH BLOOD_TOOLCHAIN=local
WORKDIR /src
COPY . .
RUN blood pkg fetch && blood build coldstart.main -o /out/bootstrap

FROM scratch
COPY --from=build /out/bootstrap /bootstrap
