// No WebAssembly and no setup: the floor to compare against.
let seen = false;
export default {
  fetch(request) {
    const cold = !seen;
    seen = true;
    return Response.json({ cold, colo: request.cf?.colo ?? null });
  },
};
