// A first property test: any valid order survives a dump and a load unchanged. fast-check generates the orders,
// and a failure prints the smallest one it found ("Counterexample").
//
// Replace ../src/db/codec, dumpOrder, loadOrder and the arbitrary with the repo's own model and its rules: draw only
// values the schema allows (the same bounds, the same nullability), so a failure is a real bug. Keep the round trip.
// With Jest globals, drop the vitest import.
import fc from "fast-check";
import { expect, it } from "vitest";

import { dumpOrder, loadOrder } from "../src/db/codec";

const order = fc.record({
  id: fc.integer({ min: 1, max: 2 ** 31 - 1 }),
  email: fc.emailAddress(),
  quantity: fc.integer({ min: 1, max: 10_000 }),
  note: fc.option(fc.string({ maxLength: 200 }), { nil: null }),
});

it("dump then load gives the same order", () => {
  fc.assert(
    fc.property(order, (o) => {
      expect(loadOrder(dumpOrder(o))).toEqual(o);
    }),
  );
});
