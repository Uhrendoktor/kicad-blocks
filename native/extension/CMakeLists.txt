cmake_minimum_required(VERSION 3.20)
project(kicad_blocks_native_extension LANGUAGES CXX)

set(KUA_SOURCE_DIR "" CACHE PATH "Checkout of Uhrendoktor/kicad-unstable-api")
set(KUA_WX_BUILD_CONFIG "" CACHE FILEPATH "wxWidgets build metadata exported by the exact target KiCad build")

if(NOT KUA_SOURCE_DIR OR NOT EXISTS "${KUA_SOURCE_DIR}/cmake/KuaExtension.cmake")
    message(FATAL_ERROR "Set KUA_SOURCE_DIR to the KUA source checkout containing cmake/KuaExtension.cmake.")
endif()
if(NOT KUA_WX_BUILD_CONFIG OR NOT EXISTS "${KUA_WX_BUILD_CONFIG}")
    message(FATAL_ERROR "Set KUA_WX_BUILD_CONFIG to the wx build metadata exported by the exact KiCad build.")
endif()

include("${KUA_SOURCE_DIR}/cmake/KuaExtension.cmake")

# The native extension links the same bridge implementation exercised by the
# standalone cross-process integration test; do not build the test executable
# as part of the production module target.
set(KICAD_BLOCKS_NATIVE_BRIDGE_BUILD_TESTS OFF)
add_subdirectory("${CMAKE_CURRENT_SOURCE_DIR}/../bridge" "${CMAKE_CURRENT_BINARY_DIR}/bridge")

kua_add_extension(kicad_blocks_native_extension
    MANIFEST "${CMAKE_CURRENT_SOURCE_DIR}/../../plugin/kicad-blocks/kua-plugin.toml"
    OUTPUT_DIRECTORY "${CMAKE_CURRENT_SOURCE_DIR}/../extensions"
    SOURCES kicad_blocks_native_extension.cpp
)

target_include_directories(kicad_blocks_native_extension PRIVATE
    "${CMAKE_CURRENT_SOURCE_DIR}/../bridge/include"
)
target_link_libraries(kicad_blocks_native_extension PRIVATE kicad_blocks_native_bridge)
kua_apply_wx_build_config(kicad_blocks_native_extension "${KUA_WX_BUILD_CONFIG}")
