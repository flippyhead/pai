"""Run: /usr/bin/python3 test_sign.py   (synthetic marks, temp folders, no keychain)"""
import json, os, re, subprocess, sys, tempfile, unittest
from pathlib import Path
import fitz
from cryptography.fernet import Fernet
from PIL import Image, ImageDraw

SCRIPT = Path(__file__).with_name("sign.py")


class SignTest(unittest.TestCase):
    def setUp(self):
        self.t = Path(tempfile.mkdtemp())
        self.env = dict(os.environ, SIGN_DOCUMENT_HOME=str(self.t / "home"), SIGN_DOCUMENT_KEY=Fernet.generate_key().decode())
        img = Image.new("RGB", (600, 200), "white")
        ImageDraw.Draw(img).rectangle((50, 80, 550, 120), fill="black")
        ImageDraw.Draw(img).rectangle((50, 80, 90, 180), fill="black")  # foot at lower left shows orientation
        img.save(self.t / "m.png")
        for person in ("peter", "alex"):
            self.ok("import", self.t / "m.png", "--person", person, "--kind", "signature")

    def run_(self, *a):
        return subprocess.run([sys.executable, str(SCRIPT), *map(str, a)], capture_output=True, text=True, env=self.env)

    def ok(self, *a):
        r = self.run_(*a); self.assertEqual(r.returncode, 0, r.stderr); return r.stdout

    def plan(self, person="peter", rotation=0):
        doc = fitz.open(); page = doc.new_page()
        page.insert_text((72, 700), "Signature: ____________"); page.set_rotation(rotation)
        src = self.t / f"d{rotation}{person}.pdf"; doc.save(src)
        p = self.t / "plan.json"
        p.write_text(json.dumps({"source": str(src), "items": [
            {"page": 1, "person": person, "kind": "signature", "rect": [100, 400, 250, 430]},
            {"page": 1, "text": "12/28/2026", "at": [300, 412]}]}))
        return src, p

    def digest(self, p):
        return re.search(r"digest (\w+)", self.ok("preview", p)).group(1)

    def test_signs_copy_and_logs(self):
        src, p = self.plan(); before = src.read_bytes()
        self.assertIn("Signature", self.ok("find", src))
        out = Path(self.ok("sign", p, "--digest", self.digest(p), "--approved", "yes").strip())
        self.assertEqual(before, src.read_bytes())
        self.assertIn("12/28/2026", fitz.open(out)[0].get_text())
        self.assertEqual(json.loads((self.t / "home/log.jsonl").read_text())["approved"], "yes")

    def test_mark_lands_in_place_on_rotated_pages(self):
        for rot in (0, 90, 180, 270):
            _, p = self.plan(rotation=rot)
            png = self.ok("preview", p).splitlines()[0]
            im = Image.open(png).convert("L"); s = 110 / 72
            self.assertLess(im.getpixel((int(175 * s), int(406 * s))), 60, rot)
            self.assertLess(im.getpixel((int(105 * s), int(425 * s))), 60, rot)
            self.assertGreater(im.getpixel((int(245 * s), int(425 * s))), 200, rot)
            text = im.crop([int(v * s) for v in (300, 400, 360, 414)])
            self.assertLess(text.getextrema()[0], 120, rot)

    def test_changed_document_needs_new_ok(self):
        src, p = self.plan(); d = self.digest(p)
        src.write_bytes(src.read_bytes() + b"\n")
        self.assertIn("changed", self.run_("sign", p, "--digest", d, "--approved", "yes").stderr)

    def test_never_overwrites_or_follows_links(self):
        src, p = self.plan(); d = self.digest(p)
        victim = self.t / "victim"
        src.with_name(f"{src.stem} (signed).pdf").symlink_to(victim)
        self.assertIn("Already exists", self.run_("sign", p, "--digest", d, "--approved", "yes").stderr)
        self.assertFalse(victim.exists())

    def test_off_page_items_are_refused(self):
        _, p = self.plan(); good = json.loads(p.read_text())
        for n, key, value in ((1, "at", [700, 412]), (1, "at", [590, 412]), (1, "at", [300, 900]), (0, "rect", [500, 400, 700, 430])):
            bad = json.loads(json.dumps(good)); bad["items"][n][key] = value; p.write_text(json.dumps(bad))
            self.assertIn("off page", self.run_("preview", p).stderr, value)

    def test_digitally_signed_pdf_without_sigflags_is_refused(self):
        src, p = self.plan(); doc = fitz.open(src)
        x = doc.get_new_xref(); doc.update_object(x, "<</Type/Sig/ByteRange[0 1 2 3]>>")
        doc.xref_set_key(doc.pdf_catalog(), "AcroForm", f"<</Fields[<</FT/Sig/V {x} 0 R>>]>>")
        doc.save(self.t / "sig.pdf"); plan = json.loads(p.read_text()); plan["source"] = str(self.t / "sig.pdf")
        p.write_text(json.dumps(plan))
        self.assertIn("digital signature", self.run_("preview", p).stderr)

    def test_key_is_read_once_per_run(self):
        sys.path.insert(0, str(SCRIPT.parent)); import sign
        calls = []; sign.read_key = lambda create: calls.append(create) or b"k"
        sign.key(create=True); sign.key(); sign.key()
        self.assertEqual(calls, [True])

    def test_imports_a_mark_from_a_pdf_area(self):
        doc = fitz.open(); doc.new_page().insert_image(fitz.Rect(100, 100, 300, 170), filename=str(self.t / "m.png")); doc.save(self.t / "m.pdf")
        self.ok("import", self.t / "m.pdf", "--person", "sam", "--kind", "initials", "--rect", "90,90,310,180")
        self.assertIn("sam.initials", self.ok("marks"))

    def test_other_people_need_authority(self):
        _, p = self.plan("alex"); d = self.digest(p)
        self.assertIn("alex", self.run_("sign", p, "--digest", d, "--approved", "yes").stderr)
        self.ok("sign", p, "--digest", d, "--approved", "yes", "--authority", "alex=text from Alex 12/28")

    def test_mark_is_encrypted_and_private(self):
        f = self.t / "home/peter.signature.mark"
        self.assertNotIn(b"PNG", f.read_bytes()[:16]); self.assertEqual(f.stat().st_mode & 0o777, 0o600)


if __name__ == "__main__":
    unittest.main()
