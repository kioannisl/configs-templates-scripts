#!/usr/bin/env python3
"""
gen_cmake.py (v2.2, Visual Studio friendly) - generate a working CMakeLists.txt (and optionally CMakePresets.json)
from a project name and a list of dependencies.

Quick examples
--------------
  python gen_cmake.py                                   # interactive
  python gen_cmake.py MyApp -d glfw=libs/glfw -d stb=libs/stb
  python gen_cmake.py MyApp -d fmt=git+https://github.com/fmtlib/fmt.git#10.2.1
  python gen_cmake.py MyApp -d SDL2=system -d OpenGL=system,target=OpenGL::GL
  python gen_cmake.py MyApp -d Boost=system,components=filesystem+system,version=1.74 --presets

Dependency syntax:   NAME=SPEC[,option=value,...]

  SPEC is one of
    <path>                 local folder or library file; kind auto-detected (subdir | prebuilt | header)
    git+<url>[#<tag>]      cloned at configure time with FetchContent and compiled with your project
    url+<archive>[#<sha256>]  .zip/.tar.gz downloaded with FetchContent and compiled with your project
    system                 found on the machine with find_package()

  options
    kind=subdir|prebuilt|header   force the detection for a local folder
    target=<cmake target>         what to link against; join several with '+'
                                  (default: NAME; NAME::NAME for system; NAME::<component> per component)
    lib=<file>[+<file>]           exact library file (prebuilt; relative to the folder or cwd)
    include=<dir>                 header folder (prebuilt/header; default: auto-detected)
    components=a+b+c              find_package COMPONENTS (system only)
    version=<x.y>                 minimum version (system only)
    tag=<tag/branch/commit>       alternative to '#tag' (git only)
    hash=<sha256>                 alternative to '#sha256' (url only)
    submodules=none|a+b           git only: don't init submodules (none) or only the listed ones
    set=KEY=VAL[+KEY=VAL]         CMake cache variables set before the dependency is added
                                  (git/url/subdir), e.g. set=BUILD_SHARED_LIBS=OFF+FMT_TEST=OFF

Visual Studio
  --presets writes a CMakePresets.json that Visual Studio's "Open Folder" CMake mode understands
  (Ninja + cl.exe, x64-debug / x64-release ...). Add --sln for a preset that generates a .sln.
  In PowerShell/cmd put each -d value in quotes when it contains commas:
        -d "spdlog=git+https://github.com/gabime/spdlog.git#v1.14.1,target=spdlog::spdlog"

Full guide: see USAGE.md
"""

import argparse
import json
import os
import re
import sys
from pathlib import Path

LIB_SUFFIXES = {".a", ".lib", ".so", ".dylib"}
STATIC_SUFFIXES = {".a", ".lib"}
LIB_DIR_NAMES = ["lib", "lib64", "lib32", "libs"]
PATH_KINDS = ("subdir", "prebuilt", "header")
KNOWN_OPTS = {"kind", "target", "components", "version", "tag", "lib", "include", "set", "hash", "submodules"}
ARCHIVE_SUFFIXES = (".zip", ".tar.gz", ".tgz", ".tar.xz", ".tar.bz2", ".7z")


def die(msg):
    sys.exit(f"error: {msg}")


# --------------------------------------------------------------------------- #
# Dependency model
# --------------------------------------------------------------------------- #
def scan_files(root, suffixes, max_depth=4):
    """Find files with the given suffixes below root (depth-limited, skips hidden dirs)."""
    root = Path(root)
    found = []
    if not root.is_dir():
        return found
    base = len(root.parts)
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if not d.startswith(".") and d != "CMakeFiles"]
        if len(Path(dirpath).parts) - base >= max_depth:
            dirnames[:] = []
        for f in filenames:
            if Path(f).suffix.lower() in suffixes:
                found.append(Path(dirpath) / f)
    return sorted(found)


def lib_stem(p):
    """foo.lib -> foo, libfoo.a -> foo, libfoo.dll.a -> foo"""
    stem = Path(p).stem
    if stem.lower().endswith(".dll"):
        stem = stem[:-4]
    if stem.startswith("lib"):
        stem = stem[3:]
    return stem


class Dep:
    def __init__(self, name, spec, opts):
        self.name = name
        self.var = re.sub(r"\W", "_", name).upper()
        self.warnings = []
        self.infos = []
        self.opts = opts
        self.path = None
        self.root = None
        self.url = None
        self.tag = None
        self.libs = {}       # prebuilt: config (None | "DEBUG" | "RELEASE") -> library file
        self.dll_files = []
        self.components = [c for c in opts.get("components", "").split("+") if c]
        self.version = opts.get("version", "")
        self.hash = None
        self.submodules = opts.get("submodules")
        self.cache_vars = []
        for item in filter(None, opts.get("set", "").split("+")):
            if "=" not in item:
                die(f"{name}: bad set= entry '{item}' (expected KEY=VALUE)")
            k, v = item.split("=", 1)
            self.cache_vars.append((k.strip(), v.strip()))

        for k in opts:
            if k not in KNOWN_OPTS:
                self.warnings.append(f"unknown option '{k}' ignored")

        low = spec.lower()
        if low.startswith(("http://", "https://")):  # bare links: guess git vs archive
            base = low.split("#")[0]
            if base.endswith(".git"):
                spec, low = "git+" + spec, "git+" + low
            elif base.endswith(ARCHIVE_SUFFIXES):
                spec, low = "url+" + spec, "url+" + low
            else:
                die(f"{name}: can't tell if '{spec}' is a git repo or an archive. "
                    "Write git+URL#TAG or url+ARCHIVE_URL#SHA256")

        if low.startswith("git+"):
            self.kind = "git"
            url, _, tag = spec[4:].partition("#")
            self.url = url
            self.tag = tag or opts.get("tag")
            if not self.tag:
                self.warnings.append("no tag given, using 'main' (pin a tag for reproducible builds: URL#TAG)")
                self.tag = "main"
        elif low.startswith("url+"):
            self.kind = "url"
            url, _, h = spec[4:].partition("#")
            self.url = url
            self.hash = h or opts.get("hash")
            if self.hash and "=" not in self.hash:
                if not re.fullmatch(r"[0-9a-fA-F]{64}", self.hash):
                    self.warnings.append("hash doesn't look like a SHA256 (64 hex chars)")
                self.hash = "SHA256=" + self.hash
            if not self.hash:
                self.warnings.append("no hash given; add #SHA256 so the download is verified")
        elif low == "system":
            self.kind = "system"
        else:
            self.path = Path(spec).expanduser().resolve()
            if not self.path.exists():
                self.warnings.append(f"path does not exist: {self.path}")
            if self.path.is_file():
                if self.path.suffix.lower() not in LIB_SUFFIXES:
                    die(f"{name}: '{self.path.name}' is a file but not a library ({', '.join(sorted(LIB_SUFFIXES))})")
                self.root = self.path.parent
                self.kind = opts.get("kind") or "prebuilt"
            else:
                self.root = self.path
                self.kind = opts.get("kind") or self.detect_kind()
            if self.kind not in PATH_KINDS:
                die(f"{name}: kind must be one of {', '.join(PATH_KINDS)} for a local path")

        if opts.get("kind") in ("git", "url", "system") and self.kind != opts["kind"]:
            need = {"git": "git+URL", "url": "url+ARCHIVE_URL", "system": "system"}[opts["kind"]]
            die(f"{name}: kind={opts['kind']} needs the spec '{need}'")

        if self.submodules is not None and self.kind != "git":
            self.warnings.append("'submodules=' only applies to git dependencies and is ignored here")
        if self.cache_vars and self.kind not in ("git", "url", "subdir"):
            self.warnings.append("'set=' only applies to git/url/subdir dependencies and is ignored here")

        if self.kind in ("prebuilt", "header") and "target" in opts:
            self.warnings.append("'target' is ignored for prebuilt/header deps (target is named after NAME)")

        # What gets passed to target_link_libraries (a list: system packages with
        # components link one imported target per component, e.g. Boost::filesystem)
        if self.kind in ("prebuilt", "header"):
            self.targets = [name]
        elif "target" in opts:
            self.targets = [t for t in opts["target"].split("+") if t]
        elif self.kind == "system" and self.components:
            self.targets = [f"{name}::{c}" for c in self.components]
        elif self.kind == "system":
            self.targets = [f"{name}::{name}"]
        else:
            self.targets = [name]

        if self.path is not None:
            self.include_dir = self.find_include_dir()
            if self.kind == "prebuilt":
                self.all_libs = scan_files(self.root, LIB_SUFFIXES)
                self.libs = self.pick_libs()
                self.lib_dirs = self.find_lib_dirs()
                self.lib_names = self.guess_lib_names()
                self.dll_files = self.find_dlls()

    # -- local-folder inspection ------------------------------------------- #
    def detect_kind(self):
        if (self.root / "CMakeLists.txt").exists():
            return "subdir"
        if scan_files(self.root, LIB_SUFFIXES):
            return "prebuilt"
        return "header"

    def find_include_dir(self):
        if "include" in self.opts:
            p = Path(self.opts["include"]).expanduser()
            options = [p] if p.is_absolute() else [self.root / p, Path.cwd() / p]
            for o in options:
                if o.is_dir():
                    return o.resolve()
            self.warnings.append(f"include dir not found: {self.opts['include']}")
        if self.kind == "prebuilt":
            for c in (self.root / "include", self.root.parent / "include", self.root.parent.parent / "include"):
                if c.is_dir():
                    return c.resolve()
            self.warnings.append("no include/ folder found near the library; headers won't be found "
                                 "(pass include=DIR)")
            return self.root
        inc = self.root / "include"
        return inc if inc.is_dir() else self.root

    def config_of(self, p):
        try:
            parts = p.relative_to(self.root).parts[:-1]
        except ValueError:
            parts = p.parts[:-1]
        low = [x.lower() for x in parts]
        if "debug" in low:
            return "DEBUG"
        if "release" in low:
            return "RELEASE"
        return None

    def pick_libs(self):
        """Choose the exact library file(s). Returns {config: Path}; empty -> fall back to find_library."""
        if "lib" in self.opts:
            cands = []
            for x in filter(None, self.opts["lib"].split("+")):
                p = Path(x).expanduser()
                options = [p] if p.is_absolute() else [self.root / p, Path.cwd() / p]
                hit = next((o for o in options if o.is_file()), None)
                if hit is None:
                    self.warnings.append(f"lib file not found: {x}")
                else:
                    cands.append(hit.resolve())
        elif self.path.is_file():
            cands = [self.path]
        else:
            cands = list(self.all_libs)

        if not cands:
            self.warnings.append("no library file (.a .lib .so .dylib) found under the path; "
                                 "falling back to find_library() at configure time")
            return {}

        want = self.name.lower()
        matched = [p for p in cands if want in lib_stem(p).lower()] or cands
        groups = {}
        for p in matched:
            groups.setdefault(self.config_of(p), []).append(p)

        def rank(p):
            exact = 0 if lib_stem(p).lower() == want else 1
            static = 0 if p.suffix.lower() in STATIC_SUFFIXES else 1
            return (static, exact, len(str(p)), str(p))

        chosen = {}
        for cfg, ps in groups.items():
            ps.sort(key=rank)
            chosen[cfg] = ps[0]
            if len(ps) > 1:
                others = ", ".join(str(x) for x in ps[1:4])
                self.warnings.append(f"several library files match; using {ps[0]} (others: {others}). "
                                     "Pick another with lib=FILE")
        for cfg, p in chosen.items():
            self.infos.append(f"library file{' (' + cfg.lower() + ')' if cfg else ''}: {p}")
        return chosen

    def find_lib_dirs(self):
        dirs = [d for d in LIB_DIR_NAMES if (self.root / d).is_dir()]
        return dirs or ["lib"]

    def find_dlls(self):
        found = scan_files(self.root, {".dll"}, 3)
        if not found and (self.root.parent / "bin").is_dir():
            found = scan_files(self.root.parent / "bin", {".dll"}, 2)
        dbg = [f for f in found if self.config_of(f) == "DEBUG"]
        if dbg and len(dbg) != len(found):
            self.warnings.append("separate Debug and Release DLLs found: only Release/generic ones are copied")
            found = [f for f in found if f not in dbg]
        return found

    def guess_lib_names(self):
        """Names for the find_library fallback: read real filenames, then NAME."""
        names = []
        for f in self.all_libs:
            stem = lib_stem(f)
            if self.name.lower() in stem.lower() and stem not in names:
                names.append(stem)
        if self.name not in names:
            names.append(self.name)
        return names

    def describe(self):
        if self.kind == "git":
            return f"{self.url} @ {self.tag}"
        if self.kind == "url":
            return self.url
        if self.kind == "system":
            return "find_package"
        return str(self.path)


def parse_dep(text):
    if "=" not in text:
        die(f"bad dependency '{text}'. Use NAME=SPEC (see --help).")
    name, rest = text.split("=", 1)
    name = name.strip()
    if not re.fullmatch(r"[A-Za-z0-9_.+-]+", name):
        die(f"bad dependency name '{name}' (letters, digits, _ . + - only)")
    parts = [p.strip() for p in rest.split(",")]
    spec, opts = parts[0].strip('"'), {}
    for p in parts[1:]:
        if "=" not in p:
            die(f"{name}: bad option '{p}' (expected key=value)")
        k, v = p.split("=", 1)
        opts[k.strip().lower()] = v.strip()
    # legacy v1 syntax: NAME=PATH::KIND
    if "::" in spec:
        head, tail = spec.rsplit("::", 1)
        if tail in PATH_KINDS:
            spec, opts["kind"] = head, tail
    if not spec:
        die(f"{name}: empty spec")
    return Dep(name, spec, opts)


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def cmake_path(path, base):
    """Path relative to the CMakeLists location (portable), else absolute."""
    try:
        rel = os.path.relpath(path, base)
        return "${CMAKE_CURRENT_SOURCE_DIR}/" + Path(rel).as_posix()
    except ValueError:  # different drive on Windows
        return Path(path).as_posix()


def cache_lines(dep):
    """set(KEY "VAL" CACHE TYPE "" FORCE) lines for a dependency's set= option."""
    out = []
    for k, v in dep.cache_vars:
        typ = "BOOL" if v.upper() in ("ON", "OFF", "TRUE", "FALSE") else "STRING"
        out.append(f'set({k} "{v}" CACHE {typ} "" FORCE)')
    return out


def safe_target(name):
    return re.sub(r"[^\w.+-]", "_", name)


def prefix_of(project):
    return re.sub(r"\W", "_", project).upper()


# --------------------------------------------------------------------------- #
# CMakeLists.txt generator
# --------------------------------------------------------------------------- #
def generate(a, deps, out_dir):
    lang = "C" if a.lang == "c" else "CXX"
    ext = "c" if a.lang == "c" else "cpp"
    target = safe_target(a.project)
    pre = prefix_of(a.project)
    L = []
    add = L.append

    add(f"cmake_minimum_required(VERSION {a.cmake_min})")
    add(f"project({a.project} VERSION {a.version} LANGUAGES {lang})")
    add("")
    add("# ---- Language settings ----")
    add(f"set(CMAKE_{lang}_STANDARD {a.std})")
    add(f"set(CMAKE_{lang}_STANDARD_REQUIRED ON)")
    add(f"set(CMAKE_{lang}_EXTENSIONS OFF)")
    add("set(CMAKE_EXPORT_COMPILE_COMMANDS ON)  # for clangd / IDEs")
    add("set_property(GLOBAL PROPERTY USE_FOLDERS ON)  # folders in Visual Studio Solution Explorer")
    add("")
    add("if(NOT CMAKE_BUILD_TYPE AND NOT CMAKE_CONFIGURATION_TYPES)")
    add('  set(CMAKE_BUILD_TYPE Release CACHE STRING "Build type" FORCE)')
    add("endif()")
    add("")
    add("# ---- Options ----")
    add(f'option({pre}_SANITIZE "Enable address+undefined sanitizers" OFF)')
    if a.tests:
        add(f'option({pre}_BUILD_TESTS "Build tests" ON)')
    add("")
    if a.type == "shared":
        add("# ---- Shared library: code from fetched static libraries must be position independent ----")
        add("set(CMAKE_POSITION_INDEPENDENT_CODE ON)")
        add("")
    add("# ---- MSVC: large template-heavy libraries (e.g. Dawn) exceed the default object-file limit ----")
    add("if(MSVC)")
    add("  add_compile_options(/bigobj)")
    add("endif()")
    add("")
    add("# ---- Sanitizers: applied globally *before* the dependencies, so fetched/subdir")
    add("#      libraries are compiled with exactly the same flags as your code ----")
    add(f"if({pre}_SANITIZE)")
    add("  if(MSVC)")
    add("    # AddressSanitizer on MSVC conflicts with the default /RTC1 debug flag")
    add(f'    string(REPLACE "/RTC1" "" CMAKE_{lang}_FLAGS_DEBUG "${{CMAKE_{lang}_FLAGS_DEBUG}}")')
    add("    add_compile_options(/fsanitize=address)")
    add("    add_link_options(/INCREMENTAL:NO)")
    add("  else()")
    add("    add_compile_options(-fsanitize=address,undefined -fno-omit-frame-pointer)")
    add("    add_link_options(-fsanitize=address,undefined)")
    add("  endif()")
    add("endif()")
    add("")

    # ---- dependencies ----
    if deps:
        add("# ---- Dependencies ----")
    fetch_included = False
    for d in deps:
        add(f"# {d.name} ({d.kind}): {d.describe()}")
        if d.kind == "system":
            args = [d.name]
            if d.version:
                args.append(d.version)
            args.append("REQUIRED")
            if d.components:
                args += ["COMPONENTS"] + d.components
            add(f"find_package({' '.join(args)})")

        elif d.kind in ("git", "url"):
            if not fetch_included:
                if any(x.kind == "url" for x in deps):
                    add("if(POLICY CMP0135)  # extract downloaded archives with the current timestamp")
                    add("  cmake_policy(SET CMP0135 NEW)")
                    add("endif()")
                add("include(FetchContent)")
                fetch_included = True
            for line in cache_lines(d):
                add(line)
            add(f"FetchContent_Declare({d.name}")
            if d.kind == "git":
                add(f"  GIT_REPOSITORY {d.url}")
                add(f"  GIT_TAG        {d.tag}")
                if not re.fullmatch(r"[0-9a-fA-F]{7,40}", d.tag):  # shallow clones don't work with commit hashes
                    add("  GIT_SHALLOW    ON")
                if d.submodules is not None:
                    subs = [x for x in d.submodules.split("+") if x and x.lower() != "none"]
                    add(f"  GIT_SUBMODULES {' '.join(subs)}" if subs else '  GIT_SUBMODULES ""')
            else:
                add(f"  URL      {d.url}")
                if d.hash:
                    add(f"  URL_HASH {d.hash}")
            add(")")
            add(f"FetchContent_MakeAvailable({d.name})")

        elif d.kind == "subdir":
            for line in cache_lines(d):
                add(line)
            p = cmake_path(d.path, out_dir)
            add(f'add_subdirectory("{p}" "${{CMAKE_BINARY_DIR}}/_deps/{d.name}")')

        elif d.kind == "prebuilt":
            inc = cmake_path(d.include_dir, out_dir)
            libs = dict(d.libs)
            if libs:
                if len(libs) == 1:  # only one file found -> use it for every configuration
                    libs = {None: next(iter(libs.values()))}
                for cfg, lp in libs.items():
                    v = f"{d.var}_LIBRARY" + (f"_{cfg}" if cfg else "")
                    add(f'set({v} "{cmake_path(lp, out_dir)}")')
                    add(f'if(NOT EXISTS "${{{v}}}")')
                    add(f'  message(FATAL_ERROR "Library file not found: ${{{v}}}")')
                    add("endif()")
                props = []
                if None not in libs:
                    cfgs = ";".join(c for c in ("DEBUG", "RELEASE") if c in libs)
                    props.append(f'IMPORTED_CONFIGURATIONS "{cfgs}"')
                if None in libs:
                    props.append(f'IMPORTED_LOCATION "${{{d.var}_LIBRARY}}"')
                for cfg in ("DEBUG", "RELEASE"):
                    if cfg in libs:
                        props.append(f'IMPORTED_LOCATION_{cfg} "${{{d.var}_LIBRARY_{cfg}}}"')
                if None not in libs and "RELEASE" in libs:
                    props.append("MAP_IMPORTED_CONFIG_RELWITHDEBINFO RELEASE")
                    props.append("MAP_IMPORTED_CONFIG_MINSIZEREL RELEASE")
                props.append(f'INTERFACE_INCLUDE_DIRECTORIES "{inc}"')
                add(f"add_library({d.name} UNKNOWN IMPORTED)")
                add(f"set_target_properties({d.name} PROPERTIES")
                for pr in props[:-1]:
                    add(f"  {pr}")
                add(f"  {props[-1]})")
            else:  # nothing found while generating: search when CMake configures
                add(f'set({d.var}_ROOT "{cmake_path(d.root, out_dir)}")')
                add(f"find_library({d.var}_LIBRARY NAMES {' '.join(d.lib_names)}")
                add(f'             HINTS "${{{d.var}_ROOT}}"')
                add("             PATH_SUFFIXES lib lib64 lib32 libs Release Debug x64 x86 Win64 Win32")
                add("                           lib/Release lib/Debug lib/x64 lib/x86")
                add("             NO_DEFAULT_PATH)")
                add(f"if(NOT {d.var}_LIBRARY)")
                add(f'  message(FATAL_ERROR "Could not find library \'{d.name}\' under ${{{d.var}_ROOT}}")')
                add("endif()")
                add(f"add_library({d.name} UNKNOWN IMPORTED)")
                add(f"set_target_properties({d.name} PROPERTIES")
                add(f'  IMPORTED_LOCATION "${{{d.var}_LIBRARY}}"')
                add(f'  INTERFACE_INCLUDE_DIRECTORIES "{inc}")')

        else:  # header-only
            inc = cmake_path(d.include_dir, out_dir)
            add(f"add_library({d.name} INTERFACE)")
            add(f'target_include_directories({d.name} INTERFACE "{inc}")')
        add("")

    # ---- target ----
    if a.sources:
        add("# ---- Sources ----")
        add("set(SOURCES")
        for s in a.sources:
            add(f"  {Path(s).as_posix()}")
        add(")")
    else:
        add("# ---- Sources (CMake re-globs automatically when files are added) ----")
        add("file(GLOB_RECURSE SOURCES CONFIGURE_DEPENDS")
        add(f"  ${{CMAKE_CURRENT_SOURCE_DIR}}/src/*.{ext})")
    add("")
    add("# ---- Headers (listed so they show up in Solution Explorer / IDE target views) ----")
    hdr_ext = ["h"] if a.lang == "c" else ["h", "hpp"]
    pats = [f"  ${{CMAKE_CURRENT_SOURCE_DIR}}/{d}/*.{e}" for d in ("include", "src") for e in hdr_ext]
    add("file(GLOB_RECURSE HEADERS CONFIGURE_DEPENDS")
    add("\n".join(pats) + ")")
    add("")

    if a.type == "exe":
        add(f"add_executable({target} ${{SOURCES}} ${{HEADERS}})")
        add(f"set_property(DIRECTORY ${{CMAKE_CURRENT_SOURCE_DIR}} PROPERTY VS_STARTUP_PROJECT {target})")
    else:
        kind = "STATIC" if a.type == "static" else "SHARED"
        add(f"add_library({target} {kind} ${{SOURCES}} ${{HEADERS}})")
    add("")
    outside = any(".." in Path(x).parts or Path(x).is_absolute() for x in (a.sources or []))
    if not outside:  # source_group(TREE) fails for files outside the source dir
        add("if(SOURCES OR HEADERS)")
        add('  source_group(TREE "${CMAKE_CURRENT_SOURCE_DIR}" FILES ${SOURCES} ${HEADERS})')
        add("endif()")
        add("")

    if a.type == "shared" and a.export_header:
        exp = f"{target.lower()}_export.h"
        add(f"# ---- DLL/shared library exports: use {target.upper()}_EXPORT on everything that is public ----")
        add(f"#      #include \"{exp}\"   then   {target.upper()}_EXPORT void my_function();")
        add("#      (without it a Windows DLL exports nothing and no .lib import library is created)")
        add("include(GenerateExportHeader)")
        add(f"set_target_properties({target} PROPERTIES CXX_VISIBILITY_PRESET hidden VISIBILITY_INLINES_HIDDEN ON)")
        add(f"generate_export_header({target})")
        add(f"target_include_directories({target} PUBLIC $<BUILD_INTERFACE:${{CMAKE_CURRENT_BINARY_DIR}}>)")
        add("")

    vis = "PRIVATE" if a.type == "exe" else "PUBLIC"
    inc_dirs = [d for d in ("include", "src") if (out_dir / d).is_dir()]
    if inc_dirs:
        add(f"target_include_directories({target} {vis}")
        for d in inc_dirs:
            add(f"  $<BUILD_INTERFACE:${{CMAKE_CURRENT_SOURCE_DIR}}/{d}>")
        if a.type != "exe" and "include" in inc_dirs:
            add("  $<INSTALL_INTERFACE:include>")
        add(")")
        add("")

    if deps:
        link_vis = "PUBLIC" if a.type == "static" else "PRIVATE"  # a DLL keeps its dependencies inside
        if a.type == "shared":
            add("# PRIVATE: dependencies stay inside the DLL. Use PUBLIC only if your public headers expose their types.")
        add(f"target_link_libraries({target} {link_vis}")
        for d in deps:
            for t in d.targets:
                add(f"  {t}")
        add(")")
        add("")

    if a.threads:
        add("find_package(Threads REQUIRED)")
        add(f"target_link_libraries({target} PRIVATE Threads::Threads)")
        add("")

    # ---- Windows DLL copy ----
    dlls = [f for d in deps if d.kind == "prebuilt" for f in d.dll_files]
    if dlls and a.type != "static" and a.copy_dlls:
        add("# ---- Windows: copy runtime DLLs next to the binary ----")
        add("if(WIN32)")
        add(f"  add_custom_command(TARGET {target} POST_BUILD")
        for f in dlls:
            add(f'    COMMAND ${{CMAKE_COMMAND}} -E copy_if_different "{cmake_path(f, out_dir)}" "$<TARGET_FILE_DIR:{target}>"')
        add("    VERBATIM)")
        add("endif()")
        add("")

    if a.win_system_dll and a.type != "static":
        add("# ---- Windows: copy system DLLs next to the binary ----")
        add("if(WIN32)")
        for dll in a.win_system_dll:
            v = f"{pre}_SYSDLL_" + re.sub(r"\W", "_", Path(dll).stem).upper()
            add(f'  find_file({v} {dll} PATHS "$ENV{{SystemRoot}}/System32" NO_DEFAULT_PATH)')
            add(f"  if({v})")
            add(f"    add_custom_command(TARGET {target} POST_BUILD")
            add(f'      COMMAND ${{CMAKE_COMMAND}} -E copy_if_different "${{{v}}}" "$<TARGET_FILE_DIR:{target}>"')
            add("      VERBATIM)")
            add("  else()")
            add(f'    message(WARNING "{dll} not found in System32")')
            add("  endif()")
        add("endif()")
        add("")

    add("# ---- Warnings & Windows/MSVC settings ----")
    add("if(MSVC)")
    msvc_opts = "/W4 /utf-8" + (" /Zc:__cplusplus" if a.lang != "c" else "")
    add(f"  target_compile_options({target} PRIVATE {msvc_opts})")
    add('  if(CMAKE_GENERATOR MATCHES "Visual Studio")')
    add(f"    target_compile_options({target} PRIVATE /MP)  # parallel compilation")
    add("  endif()")
    add("else()")
    add(f"  target_compile_options({target} PRIVATE -Wall -Wextra -Wpedantic)")
    add("endif()")
    add("if(WIN32)")
    add(f"  target_compile_definitions({target} PRIVATE NOMINMAX)  # keep std::min/std::max usable with windows.h")
    add("endif()")
    add("")

    if a.tests:
        add("# ---- Tests ----")
        add(f"if({pre}_BUILD_TESTS AND EXISTS ${{CMAKE_CURRENT_SOURCE_DIR}}/tests/CMakeLists.txt)")
        add("  enable_testing()")
        add("  add_subdirectory(tests)")
        add("endif()")
        add("")

    if a.install:
        add("# ---- Install ----")
        add("include(GNUInstallDirs)")
        add(f"install(TARGETS {target}")
        add("  RUNTIME DESTINATION ${CMAKE_INSTALL_BINDIR}")
        add("  LIBRARY DESTINATION ${CMAKE_INSTALL_LIBDIR}")
        add("  ARCHIVE DESTINATION ${CMAKE_INSTALL_LIBDIR})")
        if a.type != "exe" and "include" in inc_dirs:
            add("install(DIRECTORY include/ DESTINATION ${CMAKE_INSTALL_INCLUDEDIR})")
        add("")

    return "\n".join(L).rstrip() + "\n"


# --------------------------------------------------------------------------- #
# CMakePresets.json generator
# --------------------------------------------------------------------------- #
def generate_presets(a):
    """Presets that work in Visual Studio (Open Folder), VS Code and the command line.

    Windows presets use Ninja + cl.exe with an *external* architecture, which is what
    Visual Studio expects: it sets up the compiler environment itself. From a plain
    terminal you must use a Developer Command Prompt / Developer PowerShell.
    """
    pre = prefix_of(a.project)
    arch = a.arch
    vs_arch = {"x64": "x64", "x86": "Win32", "arm64": "ARM64"}[arch]
    vs_key = "microsoft.com/VisualStudioSettings/CMake/1.0"
    cond_win = {"type": "equals", "lhs": "${hostSystemName}", "rhs": "Windows"}
    cond_unix = {"type": "notEquals", "lhs": "${hostSystemName}", "rhs": "Windows"}

    configs = [
        ("debug", "Debug", "Debug", {}),
        ("release", "Release", "Release", {}),
        ("relwithdebinfo", "RelWithDebInfo", "RelWithDebInfo", {}),
        ("asan", "Debug + AddressSanitizer", "Debug", {f"{pre}_SANITIZE": "ON"}),
    ]

    configure = [
        {
            "name": "base",
            "hidden": True,
            "generator": "Ninja",
            "binaryDir": "${sourceDir}/out/build/${presetName}",
            "cacheVariables": {
                "CMAKE_INSTALL_PREFIX": "${sourceDir}/out/install/${presetName}",
                "CMAKE_EXPORT_COMPILE_COMMANDS": "ON",
            },
        },
        {
            "name": "windows-base",
            "hidden": True,
            "inherits": "base",
            "condition": cond_win,
            "architecture": {"value": arch, "strategy": "external"},
            "toolset": {"value": "host=x64", "strategy": "external"},
            "environment": {"CC": "cl", "CXX": "cl"},
            "vendor": {vs_key: {"hostOS": ["Windows"]}},
        },
        {
            "name": "unix-base",
            "hidden": True,
            "inherits": "base",
            "condition": cond_unix,
            "vendor": {vs_key: {"hostOS": ["Linux"]}},
        },
    ]
    build, test = [], []

    def add_preset(name, display, base, btype, extra):
        cache = {"CMAKE_BUILD_TYPE": btype}
        cache.update(extra)
        configure.append({"name": name, "displayName": display, "inherits": base, "cacheVariables": cache})
        build.append({"name": name, "configurePreset": name})
        test.append({"name": name, "configurePreset": name, "output": {"outputOnFailure": True}})

    for suffix, display, btype, extra in configs:
        add_preset(f"{arch}-{suffix}", f"{arch} {display}", "windows-base", btype, extra)
    for suffix, display, btype, extra in configs:
        add_preset(f"unix-{suffix}", f"Unix {display}", "unix-base", btype, extra)

    if a.sln:
        sln = f"vs-sln-{arch}"
        configure.append({
            "name": sln,
            "displayName": f"{a.vs_generator} ({vs_arch}) - generates a .sln",
            "generator": a.vs_generator,
            "binaryDir": "${sourceDir}/out/build/${presetName}",
            "architecture": {"value": vs_arch, "strategy": "set"},
            "condition": cond_win,
            "vendor": {vs_key: {"hostOS": ["Windows"]}},
        })
        for cfg in ("Debug", "Release"):
            build.append({"name": f"{sln}-{cfg.lower()}", "configurePreset": sln, "configuration": cfg})
            test.append({"name": f"{sln}-{cfg.lower()}", "configurePreset": sln, "configuration": cfg,
                         "output": {"outputOnFailure": True}})

    data = {
        "version": 3,
        "cmakeMinimumRequired": {"major": 3, "minor": 21, "patch": 0},
        "configurePresets": configure,
        "buildPresets": build,
    }
    if a.tests:
        data["testPresets"] = test
    return json.dumps(data, indent=2) + "\n"


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def interactive(a):
    print("== CMakeLists.txt generator ==  (Enter = accept default)\n")
    a.project = input("Project name: ").strip() or "MyProject"
    t = input("Type [exe/static/shared] (exe): ").strip().lower()
    a.type = t if t in ("exe", "static", "shared") else "exe"
    a.std = input(f"Language standard, e.g. 17 ({a.std}): ").strip() or a.std
    print("\nDependencies: NAME=PATH | NAME=git+URL#TAG | NAME=system   (+ ,target=... ,components=a+b)")
    print("Empty line to finish.")
    deps = []
    while True:
        line = input("  dependency: ").strip()
        if not line:
            break
        deps.append(line)
    a.deps = deps
    a.tests = input("Add tests support? [y/N]: ").strip().lower() == "y"
    a.install = input("Add install rules? [y/N]: ").strip().lower() == "y"
    a.presets = input("Also write CMakePresets.json (Visual Studio friendly)? [y/N]: ").strip().lower() == "y"
    if a.presets:
        a.sln = input("  Also a preset that generates a Visual Studio .sln? [y/N]: ").strip().lower() == "y"
    return a


def confirm_overwrite(path, force):
    if path.exists() and not force:
        if input(f"{path} exists. Overwrite? [y/N]: ").strip().lower() != "y":
            print(f"Skipped {path.name}")
            return False
    return True


def main():
    ap = argparse.ArgumentParser(
        description="Generate a CMakeLists.txt (and optional CMakePresets.json) from a project name and dependencies.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    ap.add_argument("project", nargs="?", help="project name")
    ap.add_argument("-d", "--dep", dest="deps", action="append", default=[],
                    metavar="NAME=SPEC[,opt=val]", help="dependency (repeatable)")
    ap.add_argument("-o", "--out-dir", default=".", help="folder to write into (default: .)")
    ap.add_argument("--type", choices=["exe", "static", "shared"], default="exe")
    ap.add_argument("--lang", choices=["cpp", "c"], default="cpp")
    ap.add_argument("--std", default=None, help="language standard number (default: 17 for C++, 11 for C)")
    ap.add_argument("--version", default="1.0.0", help="project version")
    ap.add_argument("--cmake-min", default="3.16", help="cmake_minimum_required version")
    ap.add_argument("--sources", nargs="+", help="explicit source files (default: glob src/**)")
    ap.add_argument("--threads", action="store_true", help="link Threads::Threads")
    ap.add_argument("--tests", action="store_true", help="add enable_testing() and a tests/ subdirectory")
    ap.add_argument("--install", action="store_true", help="add install() rules")
    ap.add_argument("--presets", action="store_true", help="also write CMakePresets.json (Visual Studio friendly)")
    ap.add_argument("--arch", choices=["x64", "x86", "arm64"], default="x64",
                    help="target architecture for the Windows presets (default: x64)")
    ap.add_argument("--sln", action="store_true",
                    help="with --presets: also add a preset that generates a Visual Studio .sln")
    ap.add_argument("--vs-generator", default="Visual Studio 17 2022",
                    help='generator name for --sln (default: "Visual Studio 17 2022")')
    ap.add_argument("--no-copy-dlls", dest="copy_dlls", action="store_false",
                    help="don't add the Windows post-build DLL copy step")
    ap.add_argument("--no-export-header", dest="export_header", action="store_false",
                    help="--type shared: don't generate the <NAME>_EXPORT macro header (generate_export_header)")
    ap.add_argument("--win-system-dll", action="append", default=[], metavar="NAME.dll",
                    help="Windows: copy this DLL from System32 next to the binary after the build "
                         "(repeatable), e.g. d3dcompiler_47.dll for Dawn")
    ap.add_argument("--stdout", action="store_true", help="print instead of writing files")
    ap.add_argument("--force", action="store_true", help="overwrite existing files without asking")
    a, extra = ap.parse_known_args()
    ps_hint = ("\nHint: in PowerShell/cmd a dependency containing commas must be quoted, e.g.\n"
               '  -d "spdlog=git+https://github.com/gabime/spdlog.git#v1.14.1,target=spdlog::spdlog"')
    if extra:
        if any("=" in x for x in extra):
            die(f"unrecognised argument(s): {' '.join(extra)}{ps_hint}")
        ap.error(f"unrecognized arguments: {' '.join(extra)}")
    if a.project and "=" in a.project:
        die(f"'{a.project}' looks like a dependency, not a project name.{ps_hint}")
    if a.sln:
        a.presets = True

    if a.std is None:
        a.std = "11" if a.lang == "c" else "17"
    if not a.project:
        a = interactive(a)
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.+-]*", a.project):
        die("project name must start with a letter and use only letters, digits, _ . + -")

    out_dir = Path(a.out_dir).resolve()
    deps = [parse_dep(x) for x in a.deps]
    names = [d.name for d in deps]
    dupes = {n for n in names if names.count(n) > 1}
    if dupes:
        die(f"duplicate dependency name(s): {', '.join(sorted(dupes))}")
    for d in deps:
        for i in d.infos:
            print(f"[info] {d.name}: {i}", file=sys.stderr)
        for w in d.warnings:
            print(f"[warning] {d.name}: {w}", file=sys.stderr)

    cml = generate(a, deps, out_dir)
    presets = generate_presets(a) if a.presets else None

    if a.stdout:
        print(cml)
        if presets:
            print("# ---- CMakePresets.json ----")
            print(presets)
        return

    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    out = out_dir / "CMakeLists.txt"
    if confirm_overwrite(out, a.force):
        out.write_text(cml, encoding="utf-8")
        written.append(out)
    if presets:
        pout = out_dir / "CMakePresets.json"
        if confirm_overwrite(pout, a.force):
            pout.write_text(presets, encoding="utf-8")
            written.append(pout)

    if not written:
        sys.exit("Nothing written.")
    print()
    for w in written:
        print(f"Wrote {w}")
    for d in deps:
        print(f"  - {d.name:<15} {d.kind:<9} {d.describe()}")
    print("\nBuild with:")
    if presets:
        print("  Visual Studio: File > Open > Folder..., pick a configuration (e.g. "
              f"{a.arch}-debug) in the toolbar, then Build > Build All")
        print("  Command line (Windows: run from a Developer Command Prompt / Developer PowerShell):")
        print(f"    cmake --preset {a.arch}-release")
        print(f"    cmake --build --preset {a.arch}-release")
        print("  Linux/macOS: use the unix-* presets (needs Ninja and CMake >= 3.21)")
        if a.sln:
            print(f"  Solution file:  cmake --preset vs-sln-{a.arch}   (then open out/build/vs-sln-{a.arch}/*.sln)")
    else:
        print("  cmake -S . -B build")
        print("  cmake --build build")
        print(f"  (sanitizers: cmake -S . -B build -D{prefix_of(a.project)}_SANITIZE=ON)")
        print("  Visual Studio .sln:  cmake -S . -B build-vs -G \"Visual Studio 17 2022\" -A x64")


if __name__ == "__main__":
    main()
