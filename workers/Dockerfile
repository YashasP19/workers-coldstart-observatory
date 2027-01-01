FROM public.ecr.aws/amazonlinux/amazonlinux:2023
RUN dnf -q -y install gcc
RUN curl -sSf https://sh.rustup.rs | sh -s -- -y -q --profile minimal --target wasm32-unknown-unknown
ENV PATH=/root/.cargo/bin:$PATH
WORKDIR /src
COPY wasm .
RUN cargo build -q --release --target wasm32-unknown-unknown
