// Fix 1 and 2: slim import, and build each schema only when first needed.
import sortBy from "lodash/sortBy.js";
import { z } from "zod";

const cache = [];
const schema = (i) => (cache[i] ??=
  z.object({ id: z.string(), qty: z.number().int().positive(), [`field${i}`]: z.string().optional() }));
let seen = false;

export default {
  fetch() {
    const cold = !seen;
    seen = true;
    const order = schema(0).parse({ id: "a1", qty: 2 });
    return Response.json({ cold, keys: sortBy(Object.keys(order)) });
  },
};
