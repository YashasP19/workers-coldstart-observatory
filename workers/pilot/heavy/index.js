// Synthetic positive control, NOT a typical app: app-before's imports plus deliberate CPU work at startup.
import _ from "lodash";
import { z } from "zod";

function sieve(n) {
  const composite = new Uint8Array(n);
  let count = 0;
  for (let i = 2; i < n; i++) {
    if (composite[i]) continue;
    count++;
    for (let j = i * i; j < n; j += i) composite[j] = 1;
  }
  return count;
}
let primes;
for (let r = 0; r < 40; r++) primes = sieve(1_000_000);

const schemas = Array.from({ length: 200 }, (_unused, i) =>
  z.object({ id: z.string(), qty: z.number().int().positive(), [`field${i}`]: z.string().optional() }));
let seen = false;

export default {
  fetch() {
    const cold = !seen;
    seen = true;
    const order = schemas[0].parse({ id: "a1", qty: 2 });
    return Response.json({ cold, primes, keys: _.sortBy(Object.keys(order)) });
  },
};
