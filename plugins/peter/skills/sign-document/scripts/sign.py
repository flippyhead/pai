#!/usr/bin/python3
"""Place stored signature marks on a PDF. Local only: no network access.

  sign.py marks
  sign.py import FILE --person peter --kind signature [--page 1 --rect x0,y0,x1,y1]
  sign.py find DOC.pdf
  sign.py preview PLAN.json
  sign.py sign PLAN.json --digest D --approved "words of the OK" [--authority person="basis"]

PLAN.json: {"source": "/abs/doc.pdf", "items": [
  {"page": 1, "person": "peter", "kind": "signature", "rect": [x0, y0, x1, y1]},
  {"page": 1, "text": "12/28/2026", "at": [x, baseline_y], "size": 11}]}
Coordinates are points from the top left of the page as displayed.
"""
import argparse, datetime, hashlib, io, json, os, re, subprocess, sys, tempfile
from pathlib import Path

import fitz
from cryptography.fernet import Fernet
from PIL import Image, ImageChops

HOME = Path(os.environ.get("SIGN_DOCUMENT_HOME", Path.home() / "Library/Application Support/sign-document"))
OWNER = "peter"
KINDS = ("signature", "initials")
SERVICE = "sign-document marks"
CUES = re.compile(r"signature|signed|sign here|initial|\bdate\b|^by:|_{4,}", re.I)


_key = None


def key(create=False):
    """The key, read at most once per run: every read is a macOS prompt."""
    global _key
    _key = _key or read_key(create)
    return _key


def read_key(create):
    if os.environ.get("SIGN_DOCUMENT_KEY"):  # tests
        return os.environ["SIGN_DOCUMENT_KEY"].encode()
    r = subprocess.run(["security", "find-generic-password", "-s", SERVICE, "-w"], capture_output=True, text=True)
    if r.returncode == 0:
        return r.stdout.strip().encode()
    if not create or list(HOME.glob("*.mark")):
        sys.exit("The key for the stored marks is not readable from the login keychain.")
    k = Fernet.generate_key()
    # Through stdin, so the key never appears in the process list. The empty -T trusts no
    # program, so macOS asks the user each time a command reads the key.
    subprocess.run(["security", "-i"], check=True, text=True, capture_output=True,
                   input=f'add-generic-password -a sign-document -s "{SERVICE}" -T "" -w {k.decode()}\n')
    return k


def mark_path(person, kind):
    if not re.fullmatch(r"[a-z][a-z0-9-]*", person) or kind not in KINDS:
        sys.exit(f"Bad person or kind: {person} {kind}")
    return HOME / f"{person}.{kind}.mark"


def load_mark(person, kind):
    p = mark_path(person, kind)
    if not p.exists():
        sys.exit(f"No stored {kind} for {person}.")
    return Fernet(key()).decrypt(p.read_bytes())


def cmd_import(a):
    if a.file.lower().endswith(".pdf"):
        doc = fitz.open(a.file)  # keep a reference: a page dies with its document
        page = doc[a.page - 1]
        clip = fitz.Rect(*map(float, a.rect.split(","))) if a.rect else None
        img = Image.open(io.BytesIO(page.get_pixmap(dpi=600, clip=clip).tobytes("png")))
    else:
        img = Image.open(a.file)
    img = img.convert("RGBA")
    flat = Image.new("RGBA", img.size, "white")
    flat.alpha_composite(img)
    ink = ImageChops.invert(flat.convert("L")).point(lambda v: 0 if v < 24 else v)
    box = ink.getbbox()
    if not box:
        sys.exit("That area is blank.")
    out = flat.convert("RGB").crop(box)
    out.putalpha(ink.crop(box))
    buf = io.BytesIO()
    out.save(buf, "PNG")
    HOME.mkdir(parents=True, exist_ok=True)
    HOME.chmod(0o700)
    p = mark_path(a.person, a.kind)
    if p.exists() and not a.replace:
        sys.exit(f"{a.person} already has {a.kind}. Pass --replace to overwrite.")
    write_private(p, Fernet(key(create=True)).encrypt(buf.getvalue()), replace=a.replace)
    print(f"Stored {a.kind} for {a.person} ({out.width}x{out.height}).")


def write_private(path, data, replace=False):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | (os.O_TRUNC if replace else os.O_EXCL), 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)


def open_source(data):
    if b"%PDF-" not in data[:1024]:
        sys.exit("Not a PDF. Convert it first.")
    doc = fitz.open(stream=data, filetype="pdf")
    if doc.needs_pass:
        sys.exit("This PDF needs a password.")
    # SigFlags is optional, so look for a filled signature itself.
    if doc.get_sigflags() == 3 or any(
            doc.xref_get_key(x, "ByteRange")[0] == "array" for x in range(1, doc.xref_length())):
        sys.exit("This PDF already carries a digital signature. Editing it would invalidate that signature.")
    return doc


def cmd_find(a):
    doc = open_source(Path(a.file).read_bytes())
    for page in doc:
        n = page.number + 1
        words = page.get_text("words")
        print(f"page {n}: {page.rect.width:.0f}x{page.rect.height:.0f}" + ("" if words else "  NO TEXT (scan): look at the page"))
        for w in page.widgets() or []:
            r = w.rect * page.rotation_matrix
            print(f"  field {w.field_type_string} {w.field_name!r} {[round(v) for v in r]}")
        for block in page.get_text("dict")["blocks"]:
            for line in block.get("lines", []):
                text = "".join(s["text"] for s in line["spans"]).strip()
                if CUES.search(text):
                    r = fitz.Rect(line["bbox"]) * page.rotation_matrix
                    print(f"  text {[round(v) for v in r]} {text[:90]!r}")
        for d in page.get_drawings():
            r = d["rect"] * page.rotation_matrix
            if r.width > 60 and r.height < 3:
                print(f"  rule {[round(v) for v in r]}")


def load_plan(path):
    raw = Path(path).read_bytes()
    plan = json.loads(raw)
    src = Path(plan["source"])
    # Read once: the bytes hashed here are the bytes rendered and signed.
    data = src.read_bytes()
    marks = {}
    h = hashlib.sha256(data)
    h.update(json.dumps(plan, sort_keys=True).encode())
    for person, kind in sorted({(i["person"], i["kind"]) for i in plan["items"] if "person" in i}):
        marks[person, kind] = load_mark(person, kind)
        h.update(marks[person, kind])
    return plan, src, data, marks, h.hexdigest()


def render(plan, data, marks):
    doc = open_source(data)
    for i in plan["items"]:
        if not 1 <= i["page"] <= len(doc):
            sys.exit(f"No page {i['page']}.")
        page = doc[i["page"] - 1]
        page.wrap_contents()
        if "person" in i:
            box = fitz.Rect(i["rect"])
            fits = not box.is_empty and box in page.rect
        else:
            size = i.get("size", 11)
            x, y = i["at"]
            fits = (page.rect.x0 <= x and x + fitz.get_text_length(i["text"], fontsize=size) <= page.rect.x1
                    and page.rect.y0 <= y - size and y <= page.rect.y1)
        if not fits:
            sys.exit(f"Item is off page {i['page']}: {i}")
        if "person" in i:
            page.insert_image(box * page.derotation_matrix, stream=marks[i["person"], i["kind"]],
                              keep_proportion=True, rotate=page.rotation)
        else:
            page.insert_text(fitz.Point(i["at"]) * page.derotation_matrix, i["text"],
                             fontsize=size, rotate=page.rotation)
    return doc


def cmd_preview(a):
    plan, src, data, marks, digest = load_plan(a.plan)
    doc = render(plan, data, marks)
    out = Path(tempfile.mkdtemp(prefix="sign-preview-"))
    for n in sorted({i["page"] for i in plan["items"]}):
        p = out / f"page-{n}.png"
        doc[n - 1].get_pixmap(dpi=110).save(p)
        print(p)
    print(f"digest {digest}")


def cmd_sign(a):
    plan, src, data, marks, digest = load_plan(a.plan)
    if digest != a.digest:
        sys.exit("The document, plan or marks changed since that preview. Preview again and get a new OK.")
    if not a.approved.strip():
        sys.exit("--approved must quote the OK for this document.")
    authority = dict(x.split("=", 1) for x in a.authority)
    people = sorted({i["person"] for i in plan["items"] if "person" in i})
    missing = [p for p in people if p != OWNER and not authority.get(p, "").strip()]
    if missing:
        sys.exit(f"Need --authority for: {', '.join(missing)}")
    dest = src.with_name(f"{src.stem} (signed).pdf")
    signed = render(plan, data, marks).tobytes(garbage=3, deflate=True)
    try:
        write_private(dest, signed)
    except FileExistsError:
        sys.exit(f"Already exists: {dest}")
    HOME.mkdir(parents=True, exist_ok=True)
    entry = {"at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"), "source": str(src),
             "signed": str(dest), "signed_sha256": hashlib.sha256(signed).hexdigest(), "people": people,
             "approved": a.approved, "authority": authority, "items": plan["items"]}
    fd = os.open(HOME / "log.jsonl", os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(fd, "a") as f:
        f.write(json.dumps(entry) + "\n")
    print(dest)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("marks").set_defaults(f=lambda a: print("\n".join(sorted(p.stem for p in HOME.glob("*.mark"))) or "none"))
    p = sub.add_parser("import"); p.set_defaults(f=cmd_import)
    p.add_argument("file"); p.add_argument("--person", required=True); p.add_argument("--kind", choices=KINDS, required=True)
    p.add_argument("--page", type=int, default=1); p.add_argument("--rect"); p.add_argument("--replace", action="store_true")
    p = sub.add_parser("find"); p.set_defaults(f=cmd_find); p.add_argument("file")
    p = sub.add_parser("preview"); p.set_defaults(f=cmd_preview); p.add_argument("plan")
    p = sub.add_parser("sign"); p.set_defaults(f=cmd_sign); p.add_argument("plan")
    p.add_argument("--digest", required=True); p.add_argument("--approved", required=True)
    p.add_argument("--authority", action="append", default=[], metavar="PERSON=BASIS")
    a = ap.parse_args()
    a.f(a)


if __name__ == "__main__":
    main()
