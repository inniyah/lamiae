# CMake build for Lamiae (Linux / *BSD).
#
# Quick start:
#   cmake -S . -B build
#   cmake --build build -j
#   cmake --install build --strip     # installs to bin/<platform>/ for lamiae.sh
#
# The traditional src/Makefile keeps working; both build systems can coexist.

cmake_minimum_required(VERSION 3.16)
project(Lamiae LANGUAGES C CXX)

# ---------------------------------------------------------------------------
# Options
# ---------------------------------------------------------------------------
option(LAMIAE_SYSTEM_ENET "Link against the system ENet library instead of the bundled copy" OFF)
option(LAMIAE_PCH "Use precompiled headers" ON)
option(LAMIAE_LTO "Enable link-time optimisation in non-debug builds" ON)
option(LAMIAE_BUILD_TESSFONT "Build the tessfont font conversion tool (needs FreeType)" OFF)

if(NOT CMAKE_BUILD_TYPE AND NOT CMAKE_CONFIGURATION_TYPES)
    set(CMAKE_BUILD_TYPE Release CACHE STRING "Build type" FORCE)
    set_property(CACHE CMAKE_BUILD_TYPE PROPERTY STRINGS Debug Release RelWithDebInfo MinSizeRel)
endif()

# Install next to lamiae.sh by default, so `cmake --install` behaves like `make install`.
if(CMAKE_INSTALL_PREFIX_INITIALIZED_TO_DEFAULT)
    set(CMAKE_INSTALL_PREFIX "${CMAKE_CURRENT_SOURCE_DIR}" CACHE PATH "Install prefix" FORCE)
endif()

set(CMAKE_EXPORT_COMPILE_COMMANDS ON)
set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS ON)

# Match the optimisation level of the original Makefile (-O3, assertions kept).
set(CMAKE_CXX_FLAGS_RELEASE "-O3")
set(CMAKE_C_FLAGS_RELEASE "-O2")

set(SRC "${CMAKE_CURRENT_SOURCE_DIR}/src")

# ---------------------------------------------------------------------------
# Platform
# ---------------------------------------------------------------------------
if(CMAKE_SYSTEM_NAME STREQUAL "Linux")
    set(LAMIAE_PLATFORM unix)
elseif(CMAKE_SYSTEM_NAME MATCHES "BSD|DragonFly")
    set(LAMIAE_PLATFORM bsd)
elseif(CMAKE_SYSTEM_NAME STREQUAL "SunOS")
    set(LAMIAE_PLATFORM sun)
else()
    message(WARNING "Untested platform '${CMAKE_SYSTEM_NAME}'; on Windows use src/windows/lamiae.cbp")
    set(LAMIAE_PLATFORM unk)
endif()

if(CMAKE_SIZEOF_VOID_P EQUAL 8)
    set(LAMIAE_BITS 64)
else()
    set(LAMIAE_BITS 32)
endif()

# ---------------------------------------------------------------------------
# Dependencies
# ---------------------------------------------------------------------------
find_package(PkgConfig REQUIRED)
# SDL3_mixer needs SDL 3.4
pkg_check_modules(SDL3 REQUIRED IMPORTED_TARGET sdl3>=3.4.0)
pkg_check_modules(SDL3_IMAGE REQUIRED IMPORTED_TARGET sdl3-image>=3.2.0)
pkg_check_modules(SDL3_MIXER REQUIRED IMPORTED_TARGET sdl3-mixer>=3.2.0)
# Lua 5.4 for game scripts; distributions name its pkg-config file differently
pkg_search_module(LUA REQUIRED IMPORTED_TARGET lua5.4 lua-5.4 lua54 lua>=5.4)
find_package(ZLIB REQUIRED)
set(OpenGL_GL_PREFERENCE GLVND)
find_package(OpenGL REQUIRED)

set(LAMIAE_PLATFORM_LIBS "")
if(LAMIAE_PLATFORM STREQUAL "unix")
    find_library(RT_LIBRARY rt)
    if(RT_LIBRARY)
        list(APPEND LAMIAE_PLATFORM_LIBS ${RT_LIBRARY})
    endif()
elseif(LAMIAE_PLATFORM STREQUAL "sun")
    list(APPEND LAMIAE_PLATFORM_LIBS socket nsl)
endif()

# ---------------------------------------------------------------------------
# ENet (bundled or system)
# ---------------------------------------------------------------------------
if(LAMIAE_SYSTEM_ENET)
    pkg_check_modules(ENET REQUIRED IMPORTED_TARGET libenet)
    add_library(lamiae_enet INTERFACE)
    target_link_libraries(lamiae_enet INTERFACE PkgConfig::ENET)
else()
    # Feature detection equivalent to src/check_enet.sh
    include(CheckFunctionExists)
    include(CheckStructHasMember)
    include(CheckTypeSize)

    check_function_exists(gethostbyaddr_r HAS_GETHOSTBYADDR_R)
    check_function_exists(gethostbyname_r HAS_GETHOSTBYNAME_R)
    check_function_exists(poll HAS_POLL)
    check_function_exists(fcntl HAS_FCNTL)
    check_function_exists(inet_pton HAS_INET_PTON)
    check_function_exists(inet_ntop HAS_INET_NTOP)
    check_struct_has_member("struct msghdr" msg_flags "sys/types.h;sys/socket.h" HAS_MSGHDR_FLAGS LANGUAGE C)
    set(CMAKE_EXTRA_INCLUDE_FILES "sys/types.h;sys/socket.h")
    check_type_size(socklen_t HAS_SOCKLEN_T LANGUAGE C)
    unset(CMAKE_EXTRA_INCLUDE_FILES)

    add_library(lamiae_enet STATIC
        ${SRC}/enet/callbacks.c
        ${SRC}/enet/compress.c
        ${SRC}/enet/host.c
        ${SRC}/enet/list.c
        ${SRC}/enet/packet.c
        ${SRC}/enet/peer.c
        ${SRC}/enet/protocol.c
        ${SRC}/enet/unix.c
        ${SRC}/enet/win32.c
    )
    target_include_directories(lamiae_enet PUBLIC ${SRC}/enet/include)
    foreach(def HAS_GETHOSTBYADDR_R HAS_GETHOSTBYNAME_R HAS_POLL HAS_FCNTL
                HAS_INET_PTON HAS_INET_NTOP HAS_MSGHDR_FLAGS)
        if(${def})
            target_compile_definitions(lamiae_enet PRIVATE ${def})
        endif()
    endforeach()
    if(HAVE_HAS_SOCKLEN_T)
        target_compile_definitions(lamiae_enet PRIVATE HAS_SOCKLEN_T)
    endif()
endif()

# ---------------------------------------------------------------------------
# Common compile settings (same flags as src/includes.mk)
# ---------------------------------------------------------------------------
include(CheckCXXCompilerFlag)

add_library(lamiae_common INTERFACE)
target_include_directories(lamiae_common INTERFACE ${SRC}/shared ${SRC}/engine)
target_compile_options(lamiae_common INTERFACE
    $<$<COMPILE_LANGUAGE:CXX>:-fsigned-char -ffast-math -fno-exceptions -fno-rtti>
    $<$<COMPILE_LANGUAGE:CXX>:-Wall -Wextra -Wimplicit-fallthrough -Wno-unused-parameter>
)
foreach(flag -Wlogical-op -Wduplicated-cond -Wduplicated-branches -Wno-cast-function-type)
    string(MAKE_C_IDENTIFIER "HAVE_FLAG${flag}" var)
    check_cxx_compiler_flag(${flag} ${var})
    if(${var})
        target_compile_options(lamiae_common INTERFACE $<$<COMPILE_LANGUAGE:CXX>:${flag}>)
    endif()
endforeach()
target_link_libraries(lamiae_common INTERFACE
    lamiae_enet
    PkgConfig::SDL3 PkgConfig::SDL3_IMAGE PkgConfig::SDL3_MIXER PkgConfig::LUA
)

# ---------------------------------------------------------------------------
# Sources
# ---------------------------------------------------------------------------
set(SHARED_SOURCES
    shared/crypto.cpp shared/geom.cpp shared/glemu.cpp
    shared/stream.cpp shared/tools.cpp shared/zip.cpp
)
set(ENGINE_SOURCES
    engine/aa.cpp engine/bih.cpp engine/blend.cpp engine/client.cpp
    engine/command.cpp engine/console.cpp engine/luascript.cpp engine/dynlight.cpp engine/grass.cpp
    engine/light.cpp engine/main.cpp engine/material.cpp engine/movie.cpp
    engine/normal.cpp engine/octa.cpp engine/octaedit.cpp engine/octarender.cpp
    engine/pvs.cpp engine/physics.cpp engine/rendergl.cpp engine/renderlights.cpp
    engine/rendermodel.cpp engine/renderparticles.cpp engine/rendersky.cpp
    engine/rendertext.cpp engine/renderva.cpp engine/server.cpp
    engine/serverbrowser.cpp engine/shader.cpp engine/stain.cpp engine/sound.cpp
    engine/texture.cpp engine/ui.cpp engine/water.cpp engine/world.cpp
    engine/worldio.cpp
)
set(RPG_SOURCES
    rpggame/rpg.cpp rpggame/rpgaction.cpp rpggame/rpgai.cpp rpggame/rpgcamera.cpp
    rpggame/rpgchar.cpp rpggame/rpgconfig.cpp rpggame/rpgcontainer.cpp
    rpggame/rpgeffect.cpp rpggame/rpgentities.cpp rpggame/rpginventory.cpp rpggame/rpggui.cpp
    rpggame/rpghud.cpp rpggame/rpgio.cpp rpggame/rpgitem.cpp rpggame/rpgobstacle.cpp
    rpggame/rpgplatform.cpp rpggame/rpgproj.cpp rpggame/rpgscript.cpp
    rpggame/rpgstats.cpp rpggame/rpgstatus.cpp rpggame/rpgstubs.cpp
    rpggame/rpgrender.cpp rpggame/rpgreserved.cpp rpggame/rpgrules.cpp rpggame/rpgtest.cpp
    rpggame/rpgtrigger.cpp rpggame/rpgview.cpp rpggame/waypoint.cpp
)
list(TRANSFORM SHARED_SOURCES PREPEND "${SRC}/")
list(TRANSFORM ENGINE_SOURCES PREPEND "${SRC}/")
list(TRANSFORM RPG_SOURCES PREPEND "${SRC}/")

# One object library per precompiled header, mirroring the Makefile:
# shared/*.cpp -> cube.h, engine/*.cpp -> engine.h, rpggame/*.cpp -> rpggame.h
add_library(lamiae_shared OBJECT ${SHARED_SOURCES})
add_library(lamiae_engine OBJECT ${ENGINE_SOURCES})
add_library(lamiae_rpg OBJECT ${RPG_SOURCES})
target_include_directories(lamiae_rpg PRIVATE ${SRC}/rpggame)
foreach(t lamiae_shared lamiae_engine lamiae_rpg)
    target_link_libraries(${t} PRIVATE lamiae_common)
endforeach()

if(LAMIAE_PCH)
    target_precompile_headers(lamiae_shared PRIVATE ${SRC}/shared/cube.h)
    target_precompile_headers(lamiae_engine PRIVATE ${SRC}/engine/engine.h)
    target_precompile_headers(lamiae_rpg PRIVATE ${SRC}/rpggame/rpggame.h)
endif()

add_executable(lamiae
    $<TARGET_OBJECTS:lamiae_shared>
    $<TARGET_OBJECTS:lamiae_engine>
    $<TARGET_OBJECTS:lamiae_rpg>
)
target_link_libraries(lamiae PRIVATE
    lamiae_common
    ZLIB::ZLIB OpenGL::GL
    ${LAMIAE_PLATFORM_LIBS}
)

# Name the binary the way lamiae.sh expects: lamiae64.bin (release) / lamiae64.dbg (debug)
if(CMAKE_BUILD_TYPE STREQUAL "Debug")
    set(LAMIAE_SUFFIX ".dbg")
else()
    set(LAMIAE_SUFFIX ".bin")
endif()
set_target_properties(lamiae PROPERTIES
    OUTPUT_NAME "lamiae${LAMIAE_BITS}"
    SUFFIX "${LAMIAE_SUFFIX}"
)

# ---------------------------------------------------------------------------
# Link-time optimisation
# ---------------------------------------------------------------------------
if(LAMIAE_LTO AND NOT CMAKE_BUILD_TYPE STREQUAL "Debug")
    include(CheckIPOSupported)
    check_ipo_supported(RESULT LAMIAE_IPO_OK OUTPUT LAMIAE_IPO_MSG LANGUAGES CXX)
    if(LAMIAE_IPO_OK)
        foreach(t lamiae_shared lamiae_engine lamiae_rpg lamiae)
            set_property(TARGET ${t} PROPERTY INTERPROCEDURAL_OPTIMIZATION ON)
        endforeach()
    else()
        message(STATUS "LTO not supported: ${LAMIAE_IPO_MSG}")
    endif()
endif()

# ---------------------------------------------------------------------------
# Optional: tessfont
# ---------------------------------------------------------------------------
if(LAMIAE_BUILD_TESSFONT)
    find_package(Freetype REQUIRED)
    add_executable(tessfont ${SRC}/shared/tessfont.c)
    set_source_files_properties(${SRC}/shared/tessfont.c PROPERTIES LANGUAGE CXX)
    target_link_libraries(tessfont PRIVATE Freetype::Freetype ZLIB::ZLIB)
endif()

# ---------------------------------------------------------------------------
# Install: bin/<platform>/lamiae<bits>.<suffix>, where lamiae.sh looks for it
# ---------------------------------------------------------------------------
install(TARGETS lamiae RUNTIME DESTINATION "bin/${LAMIAE_PLATFORM}")

message(STATUS "Lamiae: ${CMAKE_BUILD_TYPE} build, binary lamiae${LAMIAE_BITS}${LAMIAE_SUFFIX} -> ${CMAKE_INSTALL_PREFIX}/bin/${LAMIAE_PLATFORM}")
if(LAMIAE_SYSTEM_ENET)
    set(_enet system)
else()
    set(_enet bundled)
endif()
message(STATUS "Lamiae: ENet=${_enet} PCH=${LAMIAE_PCH} LTO=${LAMIAE_LTO}")
