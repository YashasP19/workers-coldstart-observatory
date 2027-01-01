// Runs the setup at startup, before any request.
import wasm from "./setup.wasm";

const app = new WebAssembly.Instance(wasm).exports;
const primes = app.setup(1_000_000);
let seen = false;

export default {
  fetch(request) {
    const cold = !seen;
    seen = true;
    return Response.json({ cold, primes, colo: request.cf?.colo ?? null });
  },
};
