import isolation  # noqa: F401
import unittest

from test_pack import Repo, section

ROUND = {"export function": "export function roundUp(v: number): number {\n  return Math.ceil(v)\n}\n", "arrow": "export const roundUp = (v: number) => Math.ceil(v)\nexport const LATER = {\n  a: 1,\n}\n"}
TOTAL = {
    "export function": "export function total(items: number[]): number {\n  return roundUp(items.length)%s\n}\n",
    "async export": "export default async function total(items: number[]) {\n  return roundUp(items.length)%s\n}\n",
    "const arrow": "const total = (items: number[]): number => {\n  return roundUp(items.length)%s\n};\n",
    "export const arrow": "export const total = async (items: number[]) => {\n  return roundUp(items.length)%s\n}\n",
    "arrow over lines": "export const total = (\n  items: number[],\n): number => {\n  return roundUp(items.length)%s\n}\n",
    "typed arrow": "const total: Sum = items => {\n  return roundUp(items.length)%s\n}\n",
}
AROUND = {
    "src/bill.ts": "import { total } from './money'\nexport const bill = (items: number[]) => total(items)\n",
    "tests/money.test.ts": "import { total } from '../src/money'\ntest('sum', () => expect(total([1])).toBe(1))\n",
}


class TypeScript(Repo):
    def test_each_form_brings_its_function_callers_callees_and_tests(self):
        for form, code in TOTAL.items():
            for helper, body in ROUND.items():
                with self.subTest(form, helper=helper):
                    self.base = self.commit({"src/money.ts": code % "", "src/round.ts": body, **AROUND})
                    text = self.built({"src/money.ts": code % " + 0"})
                    changed, callees = section(text, "Changed functions"), section(text, "Callees")
                    self.assertIn("### src/money.ts:1 total", changed)
                    self.assertIn("return roundUp(items.length) + 0\n}", changed)
                    self.assertIn("- src/bill.ts:2: export const bill", section(text, "Callers"))
                    self.assertIn("### src/round.ts:1 roundUp", callees)
                    self.assertNotIn("LATER", callees)
                    self.assertIn("- tests/money.test.ts:2:", section(text, "Tests that name a changed function"))

    def test_a_value_is_no_function(self):
        text = self.built({"src/sum.ts": "const size = (1 + 2) * 3\nconst names = list.map(n => n.id)\nconst both = { a: 1 }\nconst ids = (list || []).map(n => n.id)\n"})
        self.assertEqual("", section(text, "Changed functions"))


if __name__ == "__main__":
    unittest.main()
