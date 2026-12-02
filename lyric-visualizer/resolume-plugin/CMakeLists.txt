cmake_minimum_required(VERSION 3.16)
project(LyricVisualizerFFGL VERSION 0.1.0 LANGUAGES C CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_POSITION_INDEPENDENT_CODE ON)
if(APPLE)
  set(CMAKE_OSX_DEPLOYMENT_TARGET "10.15" CACHE STRING "")
  if(NOT CMAKE_OSX_ARCHITECTURES)
    set(CMAKE_OSX_ARCHITECTURES "arm64;x86_64" CACHE STRING "" FORCE)  # one bundle for Apple silicon and Intel
  endif()
endif()

# ---- FFGL SDK (Resolume's plugin SDK): use a local copy, or download it
set(FFGL_SDK_DIR "" CACHE PATH "Path to a checkout of https://github.com/resolume/ffgl (downloaded if empty)")
if(NOT FFGL_SDK_DIR)
  include(FetchContent)
  # SOURCE_SUBDIR points nowhere so only the sources are downloaded (we compile the SDK ourselves)
  FetchContent_Declare(ffgl GIT_REPOSITORY https://github.com/resolume/ffgl.git GIT_TAG master GIT_SHALLOW TRUE
    SOURCE_SUBDIR no-cmake-here)
  FetchContent_MakeAvailable(ffgl)
  set(FFGL_SDK_DIR ${ffgl_SOURCE_DIR})
endif()
set(FFGL_LIB ${FFGL_SDK_DIR}/source/lib)

# ---- built-in fallback font (Anton) so the plugin draws text even with no fonts folder
set(FONT_SRC ${CMAKE_CURRENT_SOURCE_DIR}/../web/fonts/Anton.ttf)
set(FONT_HDR ${CMAKE_CURRENT_BINARY_DIR}/generated/EmbeddedFont.h)
add_custom_command(OUTPUT ${FONT_HDR}
  COMMAND ${CMAKE_COMMAND} -DINPUT=${FONT_SRC} -DOUTPUT=${FONT_HDR} -P ${CMAKE_CURRENT_SOURCE_DIR}/cmake/embed_font.cmake
  DEPENDS ${FONT_SRC} ${CMAKE_CURRENT_SOURCE_DIR}/cmake/embed_font.cmake)

# ---- core (no OpenGL): layout, fonts, OSC — also used by the tests
add_library(lyric_core STATIC src/TextRaster.cpp src/LyricLink.cpp ${FONT_HDR})
target_include_directories(lyric_core PUBLIC src ${CMAKE_CURRENT_BINARY_DIR}/generated)
find_package(Threads REQUIRED)
target_link_libraries(lyric_core PUBLIC Threads::Threads)
if(WIN32)
  target_link_libraries(lyric_core PUBLIC ws2_32)
  target_compile_definitions(lyric_core PUBLIC NOMINMAX _CRT_SECURE_NO_WARNINGS)
endif()

# ---- the plugin
add_library(LyricVisualizer MODULE src/LyricSource.cpp ${FFGL_LIB}/FFGLSDK.cpp)
target_include_directories(LyricVisualizer PRIVATE ${FFGL_LIB})
target_link_libraries(LyricVisualizer PRIVATE lyric_core)
if(APPLE)
  target_compile_definitions(LyricVisualizer PRIVATE TARGET_OS_MAC=1)
  set_target_properties(LyricVisualizer PROPERTIES BUNDLE TRUE BUNDLE_EXTENSION bundle
    MACOSX_BUNDLE_GUI_IDENTIFIER com.intentsoundvisions.lyricvisualizer
    MACOSX_BUNDLE_BUNDLE_VERSION ${PROJECT_VERSION} MACOSX_BUNDLE_SHORT_VERSION_STRING ${PROJECT_VERSION})
  target_link_libraries(LyricVisualizer PRIVATE "-framework OpenGL" "-framework Carbon" "-framework AppKit")
elseif(WIN32)
  # GLEW comes with the FFGL SDK (deps/glew-2.1.0), linked statically like Resolume's own examples
  target_compile_definitions(LyricVisualizer PRIVATE GLEW_STATIC _WIN32_WINNT=0x0601)
  target_include_directories(LyricVisualizer PRIVATE ${FFGL_SDK_DIR}/deps/glew-2.1.0/include)
  target_link_libraries(LyricVisualizer PRIVATE opengl32 ${FFGL_SDK_DIR}/deps/glew-2.1.0/lib/Release/x64/glew32s.lib)
  set_target_properties(LyricVisualizer PROPERTIES PREFIX "" SUFFIX ".dll")
else()
  # Linux: Resolume doesn't run here; this build only checks that the plugin compiles and links.
  find_package(GLEW REQUIRED)
  find_package(OpenGL REQUIRED)
  target_link_libraries(LyricVisualizer PRIVATE GLEW::GLEW OpenGL::GL)
endif()

# ---- tests
option(LYRIC_TESTS "Build the plugin tests" ON)
if(LYRIC_TESTS)
  add_executable(plugin_tests tests/plugin_tests.cpp)
  target_link_libraries(plugin_tests PRIVATE lyric_core)
endif()
