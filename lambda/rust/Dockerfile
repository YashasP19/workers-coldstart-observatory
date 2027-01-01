# Builds the Rust bootstrap on Amazon Linux 2023 (arm64).
# JITTER=on keeps AWS-LC's CPU jitter entropy; JITTER=off matches Blood's prebuilt AWS-LC.
FROM public.ecr.aws/amazonlinux/amazonlinux:2023
RUN dnf -q -y install gcc gcc-c++ make cmake perl tar gzip binutils
RUN curl -sSf https://sh.rustup.rs | sh -s -- -y -q --profile minimal
ENV PATH=/root/.cargo/bin:$PATH
WORKDIR /src
COPY . .
RUN cargo fetch -q
ARG JITTER=on
RUN if [ "$JITTER" = off ]; then export AWS_LC_SYS_NO_JITTER_ENTROPY=1; fi; \
    cargo build -q --release && mkdir /out && cp target/release/bootstrap /out/ && \
    echo "jitter=$JITTER jent_symbols=$(nm /out/bootstrap | grep -ci jent_)" && \
    strip /out/bootstrap
