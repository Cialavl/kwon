cmake_minimum_required(VERSION 3.25)
project(Kwon LANGUAGES NONE)

set(LLVM_BUILD "${CMAKE_SOURCE_DIR}/build/native/llvm-23.1.7-x64" CACHE PATH "Configured LLVM build")
set(Python3_EXECUTABLE "C:/No_Install_Apps/python/.pixi/envs/default/python.exe" CACHE FILEPATH "Packaging interpreter")
add_custom_target(kwon-clangd
    COMMAND ${CMAKE_COMMAND} -E env "_CL_=/Y- /utf-8"
            ${CMAKE_COMMAND} --build "${LLVM_BUILD}" --target clangd clang-resource-headers --parallel 12
    COMMAND ${CMAKE_COMMAND} -E make_directory "${LLVM_BUILD}/lib/clang/23/share/clang/Basic"
    COMMAND ${CMAKE_COMMAND} -E copy_if_different
            "${CMAKE_SOURCE_DIR}/third_party/llvm-project/clang/include/clang/Basic/Builtins.td"
            "${CMAKE_SOURCE_DIR}/third_party/llvm-project/clang/include/clang/Basic/BuiltinsBase.td"
            "${LLVM_BUILD}/lib/clang/23/share/clang/Basic"
    VERBATIM USES_TERMINAL)
add_custom_target(kwon-vsix
    COMMAND "${Python3_EXECUTABLE}" -E -s -B -X utf8 tools/package_clangd.py "${LLVM_BUILD}"
    WORKING_DIRECTORY "${CMAKE_SOURCE_DIR}"
    VERBATIM USES_TERMINAL)
add_dependencies(kwon-vsix kwon-clangd)
# The script suite uses its own executable and resources, without a VSIX.
set(DEV_CLANGD "${CMAKE_SOURCE_DIR}/build/dev/native/clangd")
load_cache("${LLVM_BUILD}" READ_WITH_PREFIX LLVM_ zstd_LIBRARY)
cmake_path(GET LLVM_zstd_LIBRARY PARENT_PATH ZSTD_LIB)
cmake_path(GET ZSTD_LIB PARENT_PATH ZSTD_ROOT)
add_custom_target(kwon-clangd-dev
    COMMAND ${CMAKE_COMMAND} -E make_directory "${DEV_CLANGD}/bin"
    COMMAND ${CMAKE_COMMAND} -E copy_if_different "${LLVM_BUILD}/bin/clangd.exe" "${DEV_CLANGD}/bin/clangd-dev.exe"
    COMMAND ${CMAKE_COMMAND} -E copy_if_different "${ZSTD_ROOT}/bin/zstd.dll" "${DEV_CLANGD}/bin/"
    COMMAND ${CMAKE_COMMAND} -E copy_directory "${LLVM_BUILD}/lib/clang/23/include" "${DEV_CLANGD}/lib/clang/23/include"
    COMMAND ${CMAKE_COMMAND} -E copy_directory "${LLVM_BUILD}/lib/clang/23/share/clang/Basic" "${DEV_CLANGD}/lib/clang/23/share/clang/Basic"
    VERBATIM)
add_dependencies(kwon-clangd-dev kwon-clangd)

# Optional frontend probes use the same patched sources as the dev server.
# These two binaries are outside the VSIX packaging dependency chain.
add_custom_target(kwon-clang-dev
    COMMAND ${CMAKE_COMMAND} -E env "_CL_=/Y- /utf-8"
            ${CMAKE_COMMAND} --build "${LLVM_BUILD}" --target clang libclang --parallel 10
    COMMAND ${CMAKE_COMMAND} -E copy_if_different
            "${LLVM_BUILD}/bin/clang.exe" "${LLVM_BUILD}/bin/libclang.dll" "${DEV_CLANGD}/bin/"
    VERBATIM USES_TERMINAL)
add_dependencies(kwon-clang-dev kwon-clangd-dev)
