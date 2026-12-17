# gen_cmake.py – Usage Guide (final, v2.2)

Generates a working `CMakeLists.txt` (and optionally a Visual Studio friendly `CMakePresets.json`) from a project name and a list of dependencies.

- Requires **Python 3.7+**, no extra packages.
- The generated CMakeLists works with **CMake 3.16+** (some libraries need more, see `--cmake-min`). Presets need **CMake 3.21+** on the command line.
- Visual Studio: **2019 16.10 or newer** (2022 or newer recommended) with the "C++ CMake tools for Windows" component. See section 7.
- Used and tested with: a Dawn (WebGPU) project in Visual Studio 18 Community, `x64-debug` and `x64-asan`. The Vulkan section (8) uses the same mechanisms, but was written without building a Vulkan app.

Contents: 1 Quick start · 2 Options · 3 Dependencies · 4 `target=` table · 5 Generated file · 6 Debug/ASan with libraries · 7 Visual Studio · **8 Vulkan project** · 9 WebGPU (Dawn) project · **9b DLL (shared library)** · 10 Interactive mode · 11 Layout · 12 Troubleshooting · 13 Limitations · 14 Changes

---

## 1. Quick start

Run the script from your project root (the folder that contains `src/`). **Create `src/` (and `include/`) first**, because their include paths are only added if the folders exist when you run the script.

```bash
# Interactive: answer the prompts
python gen_cmake.py

# One-liner
python gen_cmake.py MyApp -d glfw=libs/glfw -d stb=libs/stb

# Preview only, nothing is written
python gen_cmake.py MyApp -d glfw=libs/glfw --stdout
```

Build:

```bash
cmake -S . -B build
cmake --build build
```

or, with `--presets`, open the folder in Visual Studio (section 7).

**PowerShell/cmd tip:** put every `-d` value that contains a comma in double quotes:

```
-d "spdlog=git+https://github.com/gabime/spdlog.git#v1.14.1,target=spdlog::spdlog"
```

---

## 2. Command-line reference

```
python gen_cmake.py [PROJECT] [options]
```

| Option | Default | Meaning |
|---|---|---|
| `PROJECT` | (asks interactively) | Project and target name. Must start with a letter; letters, digits, `_ . + -` allowed |
| `-d`, `--dep NAME=SPEC[,opt=val]` | none | Add a dependency. Repeat for several (section 3) |
| `-o`, `--out-dir DIR` | `.` | Folder the files are written to |
| `--type exe\|static\|shared` | `exe` | Executable, static library or shared library |
| `--lang cpp\|c` | `cpp` | Language |
| `--std N` | 17 (C++), 11 (C) | Language standard, e.g. `20` |
| `--version X.Y.Z` | `1.0.0` | Project version |
| `--cmake-min X.Y` | `3.16` | `cmake_minimum_required` version (Dawn needs 3.22, Vulkan `volk` needs 3.25) |
| `--sources F1 F2 ...` | glob `src/**` | Explicit source files instead of globbing |
| `--threads` | off | Link `Threads::Threads` |
| `--tests` | off | Add `enable_testing()` and `add_subdirectory(tests)` (if `tests/CMakeLists.txt` exists) |
| `--install` | off | Add `install()` rules |
| `--presets` | off | Also write `CMakePresets.json` (Visual Studio friendly, section 7) |
| `--arch x64\|x86\|arm64` | `x64` | Target architecture of the Windows presets |
| `--sln` | off | With `--presets`: add a preset that generates a Visual Studio `.sln` |
| `--vs-generator NAME` | `Visual Studio 17 2022` | Generator name used by `--sln` (e.g. `Visual Studio 16 2019`) |
| `--no-copy-dlls` | (copy on) | Skip the Windows DLL copy step for prebuilt libraries |
| `--no-export-header` | (header on) | With `--type shared`: don't generate the `<NAME>_EXPORT` macro header (section 9b) |
| `--win-system-dll NAME.dll` | none | Windows: copy this DLL from `System32` next to the program after the build (repeatable). Dawn needs `d3dcompiler_47.dll` this way |
| `--stdout` | off | Print the result instead of writing files |
| `--force` | off | Overwrite existing files without asking |

---

## 3. Dependencies

Format: `NAME=SPEC` or `NAME=SPEC,option=value,option=value`

`NAME` is used for CMake variable and target names (letters, digits, `_ . + -`). Names must be unique. Options are separated by commas, so a local path containing a comma doesn't work.

There are six kinds of SPEC:

| SPEC | Kind | What happens |
|---|---|---|
| `path/to/folder` with a `CMakeLists.txt` | `subdir` | `add_subdirectory()`, compiled with your project |
| `path/to/folder` or `path/to/lib.lib` with library files | `prebuilt` | `IMPORTED` target pointing at the exact library file |
| `path/to/folder` with only headers | `header` | `INTERFACE` target with the include path |
| `git+URL#TAG` | `git` | `FetchContent`, cloned at configure time, compiled with your project |
| `url+ARCHIVE_URL#SHA256` | `url` | `FetchContent` from a `.zip`/`.tar.gz`, compiled with your project |
| `system` | `system` | `find_package()` for something installed on the machine |

### 3.1 All options

| Option | Applies to | Meaning |
|---|---|---|
| `kind=subdir\|prebuilt\|header` | local path | Force the detection |
| `target=X[+Y]` | git, url, subdir, system | What to pass to `target_link_libraries`. Join several with `+`. Default: `NAME`; for `system`: `NAME::NAME`, or `NAME::<component>` for each component |
| `lib=FILE` | prebuilt | Exact library file (relative to the dependency folder or the current directory) |
| `include=DIR` | prebuilt, header | Folder with the headers |
| `components=a+b` | system | `find_package` `COMPONENTS` |
| `version=X.Y` | system | Minimum version |
| `tag=T` | git | Alternative to `#TAG` |
| `hash=H` | url | Alternative to `#SHA256` |
| `submodules=none\|a+b` | git | `none` adds `GIT_SUBMODULES ""`, `a+b` initialises only those submodules |
| `set=KEY=VAL+KEY=VAL` | git, url, subdir | CMake cache variables set **before** the dependency is added. `ON/OFF/TRUE/FALSE` become `BOOL`, anything else `STRING` |

### 3.2 Local folder or file: prebuilt, header, subdir

The script inspects the folder and picks the kind:

| Folder contains | Kind |
|---|---|
| a `CMakeLists.txt` | `subdir` |
| library files (`.a .lib .so .dylib`) anywhere below it (up to 4 levels) | `prebuilt` |
| anything else | `header` |

Force it with `kind=`: `-d mylib=third_party/mylib,kind=header`.
Paths are written relative to the CMakeLists location. A warning is printed if a path does not exist.

#### Precompiled (prebuilt) libraries

You can pass **either the folder or the library file itself**:

```bash
-d mylib=libs/mylib                        # folder: searched for the library file
-d mylib=libs/mylib/lib/Release/mylib.lib  # the file itself
-d mylib=libs/mylib,lib=lib/Release/mylib.lib,include=libs/mylib/headers
```

- The script **finds the real file while generating** and writes its exact path into the CMakeLists, so the file name doesn't need to match `NAME`. If a file is missing when CMake runs, you get an error with the full path.
- Static libraries (`.lib`, `.a`) are preferred over shared ones. Files whose name contains `NAME` are preferred.
- If the folder has `Debug/` and `Release/` subfolders, both are used (per build configuration).
- If several files match (for example `Win32/` and `Win64/`), the first is used and a **warning lists the others**. Choose one with `lib=`.
- Headers: `include/` inside the folder, or up to two levels above it. Otherwise you get a warning. Use `include=DIR`.
- If no library file exists when you run the script, a `find_library()` search is generated instead.
- The script prints `[info]` lines showing which file it chose. Check them.
- On Windows, `.dll` files below the folder (or in a sibling `bin/`) are copied next to your program after the build (not for static libraries; disable with `--no-copy-dlls`).

#### Local source folder

If the folder contains the library's **source** with a `CMakeLists.txt`, it is added with `add_subdirectory` and compiled with your project: `-d mylib=../mylib-src`.

### 3.3 Downloaded from Git: `NAME=git+URL#TAG`

Uses `FetchContent`. Needs internet access and `git` on the first configure.

```bash
-d fmt=git+https://github.com/fmtlib/fmt.git#10.2.1
-d "spdlog=git+https://github.com/gabime/spdlog.git#v1.14.1,target=spdlog::spdlog"
-d "mylib=git+https://github.com/me/mylib.git#v1.0,set=BUILD_SHARED_LIBS=OFF+MYLIB_BUILD_EXAMPLES=OFF"
```

- Put a tag, branch or commit after `#`. Pin a tag for reproducible builds. Without one the script uses `main` and warns you.
- Tags and branches get `GIT_SHALLOW ON`. Commit hashes don't (CMake can't shallow-clone those).
- A bare link ending in `.git` is recognised as git.
- The URL cannot contain `,` or `#`. SSH URLs like `git@github.com:user/repo.git` work.
- If configure fails with `Failed to update submodules`, add `submodules=none` (this was needed for Dawn).

**Why fetch instead of using a prebuilt library:** the library is compiled **with your project**, in the same configuration (Debug/Release), with the same runtime and the same sanitizer flags. See section 6. It only works if the library has a `CMakeLists.txt`.

### 3.4 Downloaded as an archive: `NAME=url+ARCHIVE_URL#SHA256`

```bash
-d zlib=url+https://github.com/madler/zlib/archive/refs/tags/v1.3.1.tar.gz#<sha256>
-d zlib=https://example.com/zlib-1.3.1.zip#<sha256>    # bare archive links work too
```

The hash (64 hex characters) verifies the download. Without it you get a warning. Recognised endings: `.zip .tar.gz .tgz .tar.xz .tar.bz2 .7z`. A bare `https://` link that is neither `.git` nor an archive is rejected with a hint.

### 3.5 Installed on the system: `NAME=system`

Generates `find_package(NAME REQUIRED)`. `NAME` must be the **package name** CMake knows (`SDL2`, `OpenGL`, `Boost`, `Vulkan`, `Qt5`, ...). Use `version=`, `components=` and `target=` as needed.

---

## 4. The `target=` option

`target=` is **what gets passed to `target_link_libraries`**. Libraries name their CMake targets differently from their folder or package, so check the library's README (the name used in its own `target_link_libraries` example).

| Library | Spec |
|---|---|
| fmt | `fmt=git+https://github.com/fmtlib/fmt.git#10.2.1` |
| spdlog | `spdlog=git+https://github.com/gabime/spdlog.git#v1.14.1,target=spdlog::spdlog` |
| nlohmann/json | `json=git+https://github.com/nlohmann/json.git#v3.11.3,target=nlohmann_json::nlohmann_json` |
| GoogleTest | `gtest=git+https://github.com/google/googletest.git#v1.14.0,target=GTest::gtest_main` |
| GLFW (fetched) | `glfw=git+https://github.com/glfw/glfw.git#3.4,set=GLFW_BUILD_DOCS=OFF+GLFW_BUILD_TESTS=OFF+GLFW_BUILD_EXAMPLES=OFF` |
| GLM (fetched) | `glm=git+https://github.com/g-truc/glm.git#1.0.1,target=glm::glm` |
| Vulkan (installed SDK) | `Vulkan=system` (links `Vulkan::Vulkan`) |
| Dawn / WebGPU | see section 9 (`target=webgpu_dawn`) |
| SDL2 (installed) | `SDL2=system` |
| OpenGL (installed) | `OpenGL=system,target=OpenGL::GL` |
| Boost (installed, with libs) | `Boost=system,components=filesystem+system` |
| Boost (headers only) | `Boost=system,target=Boost::headers` |
| Qt5 | `Qt5=system,components=Core+Widgets` |
| zlib (installed) | `ZLIB=system` |

`target=` is ignored for `prebuilt` and `header` dependencies; the script creates those targets itself and names them `NAME`.

---

## 5. What the generated CMakeLists.txt contains

1. `cmake_minimum_required` and `project`
2. Language standard (required, no compiler extensions) and `CMAKE_EXPORT_COMPILE_COMMANDS` for clangd/IDEs
3. Default build type `Release` when none is given
4. Options: `<PROJECT>_SANITIZE` (and `<PROJECT>_BUILD_TESTS` with `--tests`)
5. MSVC: `/bigobj` globally (big libraries such as Dawn need it)
6. Sanitizer flags, **applied globally before the dependencies**
7. Your dependencies, in the order you gave them
8. Sources: `file(GLOB_RECURSE ... CONFIGURE_DEPENDS)` over `src/`, or your explicit list
9. The target, with `include/` and `src/` as include directories **if they exist when you run the script**
10. `target_link_libraries`: `PRIVATE` for executables and **shared libraries (DLLs)**, `PUBLIC` for static libraries
    - shared libraries also get `CMAKE_POSITION_INDEPENDENT_CODE`, hidden symbol visibility and a generated `<name>_export.h` with the `<NAME>_EXPORT` macro (section 9b)
11. Optional: threads, DLL copy steps, tests, install rules
12. Warnings and MSVC settings

`<PROJECT>` is the project name in upper case with non-word characters replaced by `_` (`my-app` gives `MY_APP_SANITIZE`).

**Visual Studio related parts**
- Headers from `include/` and `src/` (`*.h`, `*.hpp`) are added to the target, so they show up in Solution Explorer. They are not compiled.
- `source_group(TREE ...)` and `USE_FOLDERS` mirror your folder layout in `.sln` projects (skipped if `--sources` points outside the project).
- For executables `VS_STARTUP_PROJECT` is set.
- MSVC flags: `/W4 /utf-8` and `/Zc:__cplusplus` (C++); `/MP` for the Visual Studio generators only.
- On Windows `NOMINMAX` is defined so `std::min`/`std::max` work after including `windows.h`.

**Sanitizers**

```bash
cmake -S . -B build -DMYAPP_SANITIZE=ON
```

Applied globally before the dependencies, so fetched or subdirectory libraries get exactly the same flags (prebuilt ones can't). GCC/Clang: AddressSanitizer + UBSan. MSVC: AddressSanitizer (`/fsanitize=address`), removes the conflicting `/RTC1`, turns off incremental linking. In Visual Studio pick the `x64-asan` preset. **MSVC ASan needs the "C++ AddressSanitizer" component** in the Visual Studio Installer.

---

## 6. Debug / AddressSanitizer builds with libraries

On MSVC a precompiled library must match your project's **build type and runtime**. A Release library (`/MD`) can't be linked into a Debug build (`/MDd`); typical errors: `LNK2038: mismatch detected for 'RuntimeLibrary'` or `'_ITERATOR_DEBUG_LEVEL'`.

Options, best first:

1. **Compile the library with your project** (it needs a `CMakeLists.txt`): `git+`, `url+` or a local source folder. Debug, Release and ASan then always match.
2. **Build the library yourself per configuration** and keep the files in `Debug/` and `Release/` subfolders. For ASan, build a Debug copy with `/fsanitize=address`.
3. **Don't instrument the app:** Debug without ASan, with a Debug library.
4. **Release + ASan**, if you can accept optimisations.

If the library has no `CMakeLists.txt` (only a Visual Studio project or Makefile), use options 2 to 4, or write a small `CMakeLists.txt` that lists its source files.

---

## 7. Visual Studio and CMakePresets.json (`--presets`)

### 7.1 Recommended: open the folder (no `.sln`)

1. Generate from your project root: `python gen_cmake.py MyApp -d glfw=libs/glfw --presets`
2. In Visual Studio: **File > Open > Folder...** and choose the project folder (not the build folder).
3. Pick a configuration in the toolbar, for example `x64-debug`. Visual Studio configures automatically. Watch **View > Output > "CMake"**.
4. Choose the startup item and press **F5**, or use **Build > Build All**.

Visual Studio uses `CMakePresets.json` automatically when it exists. After changing **Tools > Options > CMake > General**, close and reopen the folder.

### 7.2 Alternative: generate a `.sln`

```bash
python gen_cmake.py MyApp -d glfw=libs/glfw --presets --sln
cmake --preset vs-sln-x64
```

Open `out/build/vs-sln-x64/MyApp.sln`. Use `--vs-generator "Visual Studio 16 2019"` for VS 2019. These generators are multi-config, so you choose Debug/Release in the IDE. Don't open the `.sln` and the folder at the same time.

### 7.3 Generated presets

Build files go to `out/build/<preset>/`. Add `out/` and `.vs/` to your `.gitignore`.

| Preset | Platform | What it does |
|---|---|---|
| `x64-debug`, `x64-release`, `x64-relwithdebinfo` | Windows | Ninja + `cl.exe` |
| `x64-asan` | Windows | Debug with AddressSanitizer |
| `unix-debug`, `unix-release`, `unix-relwithdebinfo`, `unix-asan` | Linux, macOS, WSL | Ninja + default compiler |
| `vs-sln-x64` (with `--sln`) | Windows | Visual Studio generator; build presets `vs-sln-x64-debug` and `-release` |

With `--arch x86` or `--arch arm64` the Windows names change. Windows presets are hidden on Linux and the reverse. Test presets (with `--tests`) work from Test Explorer or `ctest --preset x64-debug`.

### 7.4 Command line on Windows

Ninja needs the compiler environment. Use **"x64 Native Tools Command Prompt for VS"**, **Developer Command Prompt** or **Developer PowerShell for VS**, then:

```bash
cmake --preset x64-release
cmake --build --preset x64-release
```

A plain terminal gives "No CMAKE_CXX_COMPILER could be found", or fails at link time with missing runtime libraries. **If something builds inside Visual Studio but not in a terminal, this is the reason.**

### 7.5 clang-cl

Change `"CC"` and `"CXX"` in the `windows-base` preset from `cl` to `clang-cl` (needs the "C++ Clang tools for Windows" component).

### 7.6 If Visual Studio still complains

- **View > Output**, choose **CMake**. The first error there matters.
- **Project > Delete Cache and Reconfigure**, then close and reopen the folder. Delete `.vs` and `out` if needed.
- `cmake --list-presets` (CMake 3.20+): if the file is invalid, Visual Studio silently falls back to its default presets.
- The opened folder must contain `CMakeLists.txt` at its top level.

---

## 8. Vulkan project

### 8.1 What you need

1. **The Vulkan SDK** from LunarG (vulkan.lunarg.com). The installer sets the `VULKAN_SDK` environment variable, which CMake's `find_package(Vulkan)` uses. **Restart Visual Studio / your terminal after installing**, otherwise it won't see the variable.
2. **A GPU driver with Vulkan support.** Check with `vulkaninfo --summary` (in the SDK's `Bin` folder).
3. **CMake 3.21 or newer** is recommended (`Vulkan::Headers`; `Vulkan::glslc` needs 3.19). Use `--cmake-min 3.21`.
4. Linux: install the SDK or your distribution's Vulkan development packages. GLFW needs the X11 development packages (on Debian/Ubuntu `xorg-dev`) or the Wayland ones. macOS goes through MoltenVK in the SDK, which this guide doesn't cover.

### 8.2 Generate the project

Windows (one line; works in PowerShell and cmd):

```
python gen_cmake.py VkApp --std 20 --cmake-min 3.21 --tests --presets -d Vulkan=system -d "glfw=git+https://github.com/glfw/glfw.git#3.4,set=GLFW_BUILD_DOCS=OFF+GLFW_BUILD_TESTS=OFF+GLFW_BUILD_EXAMPLES=OFF" -d "glm=git+https://github.com/g-truc/glm.git#1.0.1,target=glm::glm"
```

What this does:

| Part | Result |
|---|---|
| `Vulkan=system` | `find_package(Vulkan REQUIRED)`; links `Vulkan::Vulkan` (headers and the loader library from the SDK) |
| `glfw=git+...#3.4` | GLFW is downloaded and compiled with your project. It creates the window and the Vulkan surface. The `set=` part switches off its docs, tests and examples |
| `glm=git+...#1.0.1,target=glm::glm` | GLM (math library) |
| `--tests --presets` | tests folder hook, `CMakePresets.json` for Visual Studio |

Project layout:

```
VkApp/
  CMakeLists.txt        <- generated
  CMakePresets.json     <- generated
  src/main.cpp
  shaders/              (GLSL: triangle.vert, triangle.frag, ...)
  cmake/Shaders.cmake   (section 8.4)
  tests/CMakeLists.txt  (optional)
```

Create `src/` before running the script (section 1). Open the folder in Visual Studio and select `x64-debug`.

### 8.3 Smoke test (`src/main.cpp`)

This opens no window. It checks that GLFW, the loader and your GPU driver work together, and lists the GPUs:

```cpp
#define GLFW_INCLUDE_VULKAN
#include <GLFW/glfw3.h>

#include <iostream>
#include <vector>

int main() {
    if (!glfwInit()) {
        std::cerr << "glfwInit failed\n";
        return 1;
    }
    if (!glfwVulkanSupported()) {
        std::cerr << "Vulkan is not supported (no loader or driver found)\n";
        glfwTerminate();
        return 1;
    }

    uint32_t extCount = 0;
    const char** exts = glfwGetRequiredInstanceExtensions(&extCount);

    VkApplicationInfo app{VK_STRUCTURE_TYPE_APPLICATION_INFO};
    app.pApplicationName = "VkApp";
    app.apiVersion = VK_API_VERSION_1_1;

    VkInstanceCreateInfo info{VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO};
    info.pApplicationInfo = &app;
    info.enabledExtensionCount = extCount;
    info.ppEnabledExtensionNames = exts;

    VkInstance instance = VK_NULL_HANDLE;
    if (vkCreateInstance(&info, nullptr, &instance) != VK_SUCCESS) {
        std::cerr << "vkCreateInstance failed\n";
        glfwTerminate();
        return 1;
    }

    uint32_t count = 0;
    vkEnumeratePhysicalDevices(instance, &count, nullptr);
    std::vector<VkPhysicalDevice> devices(count);
    vkEnumeratePhysicalDevices(instance, &count, devices.data());
    for (VkPhysicalDevice device : devices) {
        VkPhysicalDeviceProperties props;
        vkGetPhysicalDeviceProperties(device, &props);
        std::cout << "GPU: " << props.deviceName << "\n";
    }

    vkDestroyInstance(instance, nullptr);
    glfwTerminate();
    return 0;
}
```

### 8.4 Compiling shaders (GLSL to SPIR-V)

The script doesn't generate shader rules. Put them in their own file so re-running the script doesn't wipe them.

`cmake/Shaders.cmake`:

```cmake
# Usage (at the end of CMakeLists.txt, after the target exists):
#   include(cmake/Shaders.cmake)
#   compile_shaders(VkApp shaders)
# Compiles shaders/*.vert, *.frag, *.comp to <build>/shaders/*.spv with glslc
# and defines SHADER_DIR for the target.
function(compile_shaders TARGET SHADER_FOLDER)
  file(GLOB SHADER_SOURCES CONFIGURE_DEPENDS
       ${CMAKE_CURRENT_SOURCE_DIR}/${SHADER_FOLDER}/*.vert
       ${CMAKE_CURRENT_SOURCE_DIR}/${SHADER_FOLDER}/*.frag
       ${CMAKE_CURRENT_SOURCE_DIR}/${SHADER_FOLDER}/*.comp)
  set(OUT_DIR ${CMAKE_BINARY_DIR}/shaders)
  file(MAKE_DIRECTORY ${OUT_DIR})

  set(SPV_FILES)
  foreach(SRC ${SHADER_SOURCES})
    get_filename_component(NAME ${SRC} NAME)
    set(SPV ${OUT_DIR}/${NAME}.spv)
    add_custom_command(
      OUTPUT ${SPV}
      COMMAND Vulkan::glslc ${SRC} -o ${SPV}
      DEPENDS ${SRC}
      VERBATIM)
    list(APPEND SPV_FILES ${SPV})
  endforeach()

  add_custom_target(${TARGET}_shaders DEPENDS ${SPV_FILES})
  add_dependencies(${TARGET} ${TARGET}_shaders)
  target_compile_definitions(${TARGET} PRIVATE SHADER_DIR="${OUT_DIR}")
endfunction()
```

Then add these two lines to the **end** of the generated `CMakeLists.txt` (and again after regenerating it):

```cmake
include(cmake/Shaders.cmake)
compile_shaders(VkApp shaders)
```

In C++: `std::string path = std::string(SHADER_DIR) + "/triangle.vert.spv";`

`Vulkan::glslc` comes with the SDK. If CMake says the target doesn't exist, your SDK or CMake is too old, or the SDK was installed without it.

### 8.5 Optional extras

| Want | Command part |
|---|---|
| **volk** (loads Vulkan functions at run time; needs CMake 3.25 and an SDK that ships volk) | `--cmake-min 3.25 -d "Vulkan=system,components=volk,target=Vulkan::Vulkan+Vulkan::volk"` |
| **Vulkan Memory Allocator** (header-only; define `VMA_IMPLEMENTATION` in exactly one `.cpp`) | `-d "VulkanMemoryAllocator=git+https://github.com/GPUOpen-LibrariesAndSDKs/VulkanMemoryAllocator.git#<tag>"` (use a current release tag from its GitHub page) |
| Only headers, no loader (you load Vulkan yourself) | `-d Vulkan=system,target=Vulkan::Headers` |
| stb, other header-only libs | `-d stb=libs/stb` (folder with the headers) |

Dear ImGui has no CMake build of its own, so add its source files to `src/` or a small library of your own.

### 8.6 Validation layers

The SDK includes `VK_LAYER_KHRONOS_validation`. Enable it in your instance creation code (`ppEnabledLayerNames`) in Debug builds, or switch it on with the SDK's **Vulkan Configurator** (`vkconfig`). If the layer can't be found, run the SDK installer again or check that `VULKAN_SDK` is set.

### 8.7 Vulkan troubleshooting

| Problem | Fix |
|---|---|
| `Could NOT find Vulkan (missing: Vulkan_LIBRARY Vulkan_INCLUDE_DIR)` | SDK not installed or `VULKAN_SDK` not set. Install it, **restart Visual Studio**, then Project > Delete Cache and Reconfigure. Check with `echo %VULKAN_SDK%` |
| `Target "Vulkan::glslc" not found` / glslc missing | CMake older than 3.19, or the SDK has no `glslc`. Update CMake or reinstall the SDK with its tools |
| Program says "Vulkan is not supported" / `vkCreateInstance` fails | No driver with Vulkan support, or `vulkan-1.dll` is missing. Update the GPU driver; check `vulkaninfo --summary` |
| GLFW fails to configure on Linux | Install the X11 (`xorg-dev`) or Wayland development packages |
| Works in `x64-debug`, crashes or misbehaves only in `x64-asan` | Some GPU drivers and layers don't cope well with AddressSanitizer. Develop in `x64-debug` and use `x64-asan` for your own code checks |
| Shaders not found at run time | Use the `SHADER_DIR` path from section 8.4, or copy the `.spv` files next to the program |

---

## 9. WebGPU (Dawn) project

Dawn is Google's WebGPU implementation. This command created the working `WMuehle` project (C++20, tests, Dawn):

```
python gen_cmake.py WMuehle --std 20 --tests --presets --cmake-min 3.22 --win-system-dll d3dcompiler_47.dll -d "dawn=git+https://github.com/google/dawn.git#v20261026.205545,target=webgpu_dawn,submodules=none,set=DAWN_FETCH_DEPENDENCIES=ON+DAWN_BUILD_MONOLITHIC_LIBRARY=STATIC+DAWN_BUILD_SAMPLES=OFF+DAWN_BUILD_TESTS=OFF+TINT_BUILD_CMD_TOOLS=OFF+TINT_BUILD_TESTS=OFF+TINT_BUILD_DOCS=OFF+DAWN_USE_GLFW=OFF"
```

What each part is for:

| Part | Reason |
|---|---|
| `--cmake-min 3.22` | Dawn requires CMake 3.22 |
| `git+...#v20261026...` | Dawn publishes nightly tags (`vYYYYMMDD.HHMMSS`). Pin one; newer tags may change the API |
| `target=webgpu_dawn` | the target your code links |
| `submodules=none` | otherwise CMake fails with `Failed to update submodules`; Dawn downloads its own dependencies |
| `DAWN_FETCH_DEPENDENCIES=ON` | Dawn's Python script downloads its third-party code (needs **git and Python on PATH**) |
| `DAWN_BUILD_MONOLITHIC_LIBRARY=STATIC` | one static library, no DLL to ship |
| samples/tests/Tint tools/GLFW `OFF` | less to build (add GLFW again if you want a window) |
| `--win-system-dll d3dcompiler_47.dll` | Dawn's Direct3D 12 backend looks for this DLL next to the program; without it device creation fails with `DynamicLib.Open: d3dcompiler_47.dll` |

Things to expect:
- The **first build is very long** (hundreds of steps). Later builds are quick.
- Without the "C++ AddressSanitizer" Visual Studio component, `x64-asan` fails with `LNK1104 ... clang_rt.asan_dynamic_runtime_thunk-x86_64.lib`.
- `/bigobj` is added automatically on MSVC (otherwise `C1128: number of sections exceeded object file format limit`).
- Warnings like `Couldn't load Vulkan` are harmless if the Direct3D backend works.
- Set a device-lost callback in your code, otherwise Dawn prints a warning.
- **Backup tip:** don't archive the `out/` folder (many GB). Keep the source files, `CMakeLists.txt`, `CMakePresets.json`, the script and this guide; the rest is regenerated.

---

## 9b. Making a DLL (shared library), for example a WebGPU DLL

Same as section 9, but with `--type shared`. Example for a DLL called `IGPU`:

```
python gen_cmake.py IGPU --type shared --std 20 --cmake-min 3.22 --tests --presets --win-system-dll d3dcompiler_47.dll -d "WebGPU=git+https://github.com/google/dawn.git#v20261026.205545,target=webgpu_dawn,submodules=none,set=DAWN_FETCH_DEPENDENCIES=ON+DAWN_BUILD_MONOLITHIC_LIBRARY=STATIC+DAWN_BUILD_SAMPLES=OFF+DAWN_BUILD_TESTS=OFF+TINT_BUILD_CMD_TOOLS=OFF+TINT_BUILD_TESTS=OFF+TINT_BUILD_DOCS=OFF+DAWN_USE_GLFW=OFF" --force
```

**Copy the whole `-d` part.** The options after the URL are not optional for Dawn:
- without `submodules=none` the configure fails with `Failed to update submodules`
- without `target=webgpu_dawn` CMake links a target that doesn't exist (the dependency *name* is not the target name)
- without the `set=` options Dawn also builds its samples and tests, and fetches its dependencies incorrectly
- without `--cmake-min 3.22` Dawn refuses to configure

What `--type shared` adds to the generated CMakeLists:

| Addition | Why |
|---|---|
| `CMAKE_POSITION_INDEPENDENT_CODE ON` before the dependencies | static libraries that end up inside a shared library need it on Linux/macOS (harmless on Windows) |
| `generate_export_header(IGPU)` and hidden symbol visibility | A Windows DLL exports **nothing** by default, so no `.lib` import library is created and nobody can link to it. The generated header `igpu_export.h` defines the macro `IGPU_EXPORT` |
| dependencies linked `PRIVATE` | Dawn is compiled **into** your DLL. Users of the DLL must not link it again. Change to `PUBLIC` only if your public headers expose Dawn types |
| DLL copy step (`--win-system-dll`) | `d3dcompiler_47.dll` is copied next to your DLL after the build |

Use the export macro on everything that should be callable from outside. A C interface is the most portable (works with any compiler and language):

```cpp
// include/igpu.h
#pragma once
#include "igpu_export.h"   // generated into the build folder, found automatically

#ifdef __cplusplus
extern "C" {
#endif

IGPU_EXPORT int         igpu_init(void);          // 0 = ok
IGPU_EXPORT const char* igpu_adapter_name(void);
IGPU_EXPORT void        igpu_shutdown(void);

#ifdef __cplusplus
}
#endif
```

Implement these in `src/igpu.cpp` (include `igpu.h` there, and keep Dawn headers out of `igpu.h`, so users of the DLL don't need Dawn).

Using the DLL from another program: it needs `igpu.h`, `igpu_export.h`, `IGPU.lib` (import library) and `IGPU.dll` next to its `.exe`. If device creation fails with a `d3dcompiler_47.dll` error, copy that DLL next to the **host `.exe`** as well; Dawn may look there.

Notes:
- Build the host program and the DLL with the same toolchain and architecture. Mixing an ASan DLL with a non-ASan program is a common source of trouble, so start with `x64-debug` for both.
- Pass only C types (or your own plain structs) across the DLL boundary. Passing `std::string` or `std::vector` between separately built modules breaks if the compilers or runtimes differ.
- Don't let C++ exceptions escape from the DLL's exported functions.
- Dawn is compiled with your project's C++ standard (the `--std` value applies globally). If you pick `--std 23` and see compile errors inside Dawn files, try `--std 20`.

---

## 10. Interactive mode

Run with no arguments:

```
Project name: MyApp
Type [exe/static/shared] (exe):
Language standard, e.g. 17 (17): 20
Dependencies: NAME=PATH | NAME=git+URL#TAG | NAME=system
  dependency: glfw=libs/glfw
  dependency: Boost=system,components=filesystem
  dependency:
Add tests support? [y/N]:
Add install rules? [y/N]:
Also write CMakePresets.json (Visual Studio friendly)? [y/N]: y
  Also a preset that generates a Visual Studio .sln? [y/N]:
```

An empty dependency line ends the list. Other options (`--lang`, `--sources`, `--cmake-min`, `--win-system-dll`, ...) are only available on the command line.

---

## 11. Typical project layout

```
MyApp/
  CMakeLists.txt        <- generated
  CMakePresets.json     <- generated with --presets
  out/                  (preset build output, git-ignore it)
  src/main.cpp
  include/              (optional, added to include paths)
  libs/glfw/{include,lib,bin}
  libs/stb/stb_image.h
  tests/CMakeLists.txt  (optional, used with --tests)
```

`--tests` only hooks up an existing `tests/CMakeLists.txt`; it doesn't create one. A working example (Catch2 via FetchContent, built from `src/` without `main.cpp`) is part of the WMuehle project.

---

## 12. Troubleshooting

| Problem | Fix |
|---|---|
| `Library file not found: <path>` | The file moved or was renamed after generating, or you generated in another folder. Re-run the script or fix the path in the CMakeLists |
| `Could not find library 'X' under ...` | No library file found when generating. Check the path, or point at the file: `-d X=path/to/X.lib` |
| Wrong library picked (Win32 vs Win64, ...) | Read the `[warning]` lines, then use `lib=FILE` |
| Headers not found | Use `include=DIR` |
| Linking fails (`unresolved external`, `file format not recognized`) | The library must match your compiler family, architecture (x86/x64) and runtime. A `.lib` from MSVC, MinGW or C++ Builder's classic (OMF) compiler can't be mixed. See section 6 |
| `LNK2038: mismatch detected for 'RuntimeLibrary'` | Release library in a Debug build (or the reverse). Compile the library with your project (section 6) |
| `.a` file ignored when using MSVC | MSVC links `.lib`; `.a` is for GCC/MinGW/Clang-GNU. Use the matching toolchain |
| Undefined references at link time | Wrong `target=`, a missing dependency, or the wrong kind. Try `kind=...` |
| `Target "X" links to "Y::Y" but the target was not found` | Wrong `target=` (section 4), or the package didn't create that target |
| `find_package` can't find a system package | Install its development package, or pass `-DCMAKE_PREFIX_PATH=/path/to/install` |
| `Could NOT find Vulkan` | See section 8.7 |
| FetchContent fails | No internet, no `git`, or a wrong URL or tag |
| `Failed to update submodules` (Dawn) | Add `submodules=none` to that git dependency. For Dawn use the complete `-d` line from section 9 or 9b. Delete the build folder (`out/build/<preset>`) afterwards, otherwise the half-cloned folder stays broken |
| Link error about a target like `WebGPU` not found | The dependency **name** isn't the CMake target. Add `target=webgpu_dawn` (or the right target, section 4) |
| A DLL builds but has no `.lib` and exports nothing | Use `--type shared` (the export header is generated) and mark functions with `<NAME>_EXPORT` (section 9b) |
| `C1128: number of sections exceeded object file format limit` | `/bigobj` is added automatically by the current version. Re-generate, or add `add_compile_options(/bigobj)` for MSVC |
| `DynamicLib.Open: d3dcompiler_47.dll` (Dawn) | Use `--win-system-dll d3dcompiler_47.dll`, or copy the DLL next to the `.exe` |
| `LNK1104 ... clang_rt.asan_dynamic_runtime_thunk-x86_64.lib` | Install the "C++ AddressSanitizer" component in the Visual Studio Installer, for the MSVC version you use. Build from inside Visual Studio or an x64 Native Tools prompt |
| Builds in Visual Studio but not in a terminal | Use the "x64 Native Tools Command Prompt for VS" (section 7.4) |
| New `.cpp` files are not compiled | They must be under `src/` for globbing. Otherwise use `--sources` and re-run |
| `Unknown CMake command target_link_options` | CMake older than 3.13. Raise `--cmake-min` or upgrade |
| `cmake --preset` is not recognised | You need CMake 3.21+ on the command line (Visual Studio brings its own) |
| Visual Studio shows only default presets | `CMakePresets.json` is invalid. Run `cmake --list-presets` |
| `No CMAKE_CXX_COMPILER could be found` / `cl` not found | Use a Developer prompt (section 7.4) |
| Ninja not found | Install "C++ CMake tools for Windows" in the Visual Studio Installer |
| `unrecognised argument(s): target=...` | PowerShell split a comma into separate arguments. Put the whole `-d` value in double quotes |
| `/RTC1` or ASan errors on MSVC | Use the `x64-asan` preset, or configure with `-D<PROJECT>_SANITIZE=ON` in a fresh build folder |
| Headers missing in Solution Explorer | They must be in `include/` or `src/` as `.h`/`.hpp` |
| Header-only folder detected as `subdir` | It contains a `CMakeLists.txt`. Use `kind=header` |
| Existing file is not overwritten | Answer `y` at the prompt or use `--force` |

---

## 13. Limitations

- Dependency specs are split on `,`, so local paths containing a comma don't work.
- Dependencies are not resolved transitively. If library A needs B, add both.
- Unusual libraries (custom find modules, special build options) may need manual edits. Library-specific options for fetched libraries can be passed with `set=`.
- Prebuilt libraries with separate Debug and Release files that are *not* in `Debug/`/`Release/` folders (for example `fmtd.lib` and `fmt.lib` side by side) are linked as one file. Edit the generated part, or use `lib=`.
- Shader compilation rules (Vulkan) aren't generated; see section 8.4.
- Re-running the script regenerates the files, so keep manual edits in separate files (like `cmake/Shaders.cmake`) or merge them back.
- Only the Dawn project was built end to end. The Vulkan section follows the CMake and GLFW documentation but wasn't built here.

---

## 14. Changes

### v2.2 (final)
- `--type shared`: position independent code, generated export header (`--no-export-header` to skip), dependencies linked `PRIVATE`
- `url+ARCHIVE#SHA256` dependencies, bare `.git` and archive links recognised
- Options: `set=`, `submodules=`, `lib=`, `include=`, `hash=`
- `--win-system-dll NAME.dll`
- `/bigobj` on MSVC, sanitizer flags applied globally before the dependencies
- Prebuilt libraries: recursive search, exact file paths, Debug/Release variants, direct file paths, clearer messages

### v2.1 (Visual Studio support)
- Presets rewritten for Visual Studio: Ninja, `cl.exe`, external architecture, `x64-*` names, `out/build/`, host OS filtering; Linux/macOS presets are `unix-*`
- New: `--arch`, `--sln`, `--vs-generator`
- Headers in the target, source groups, startup project, `/utf-8`, `/Zc:__cplusplus`, `/MP`, `NOMINMAX`, MSVC AddressSanitizer support
- Helpful error when PowerShell splits an unquoted `-d` value

### v2
- `git+URL#TAG` and `NAME=system` dependencies, `target=`, `components=`, `version=`
- `--presets`, Windows DLL copy, duplicate names rejected
- Forcing a local folder's kind is `NAME=PATH,kind=subdir` (the old `NAME=PATH::subdir` still works)

### v1
- Project name plus local dependency folders
