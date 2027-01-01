// The fix: run the setup only when a request first needs it.
import wasm from "./setup.wasm";

let primes;
let seen = false;

export default {
  fetch(request) {
    const cold = !seen;
    seen = true;
    primes ??= new WebAssembly.Instance(wasm).exports.setup(1_000_000);
    return Response.json({ cold, primes, colo: request.cf?.colo ?? null });
  },
};
