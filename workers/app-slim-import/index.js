// Fix 1: import only the function that is used.
import sortBy from "lodash/sortBy.js";
import { z } from "zod";

const schemas = Array.from({ length: 200 }, (_unused, i) =>
  z.object({ id: z.string(), qty: z.number().int().positive(), [`field${i}`]: z.string().optional() }));
let seen = false;

export default {
  fetch() {
    const cold = !seen;
    seen = true;
    const order = schemas[0].parse({ id: "a1", qty: 2 });
    return Response.json({ cold, keys: sortBy(Object.keys(order)) });
  },
};
