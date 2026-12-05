import os
import shutil
import subprocess
from pathlib import Path

from setuptools import setup
from setuptools.command.sdist import sdist

HERE = Path(__file__).resolve().parent

# What build_ffi.py compiles and includes, by repository. The sdist carries these under
# third_party/ so that it builds without the two checkouts.
VENDOR = {
    "libshieldnet": ("SHIELDNET_DIR", [
        "LICENSE", "NOTICE", "include/**/*.h", "src/*.c", "vendor/*.[ch]",
        "port/*.h", "port/shieldnet_os_posix.c",
    ]),
    "libshieldnet-client": ("SHIELDNET_CLIENT_DIR", [
        "LICENSE", "NOTICE", "include/*.h", "src/*.[ch]", "vendor/mdns/*",
    ]),
}


class sdist_with_deps(sdist):
    def make_release_tree(self, base_dir, files):
        super().make_release_tree(base_dir, files)
        sources = []
        for name, (env, patterns) in VENDOR.items():
            vendored = HERE / "third_party" / name
            src = Path(os.environ.get(env, vendored if vendored.is_dir() else HERE.parent / name))
            dst = Path(base_dir) / "third_party" / name
            for pattern in patterns:
                matches = sorted(p for p in src.glob(pattern) if p.is_file())
                if not matches:
                    raise SystemExit(f"pyshieldnet: no {pattern} in {src}; set {env}")
                for p in matches:
                    out = dst / p.relative_to(src)
                    out.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(p, out)
            if src == vendored:
                old = (HERE / "third_party" / "SOURCES").read_text().splitlines()
                sources += [line + "\n" for line in old if line.split(" ")[0] == name]
                continue
            try:
                rev = subprocess.run(
                    ["git", "-C", str(src), "describe", "--tags", "--always", "--dirty"],
                    capture_output=True, text=True,
                ).stdout.strip()
            except OSError:
                rev = ""
            sources.append(f"{name} {rev or 'unknown'}\n")
        (Path(base_dir) / "third_party" / "SOURCES").write_text("".join(sources))


setup(cffi_modules=["build_ffi.py:ffibuilder"], cmdclass={"sdist": sdist_with_deps})
