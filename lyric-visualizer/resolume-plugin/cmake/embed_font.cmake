# Turns a font file into a C++ header (the plugin's built-in fallback font).
file(READ "${INPUT}" HEX HEX)
string(LENGTH "${HEX}" N)
math(EXPR BYTES "${N} / 2")
string(REGEX REPLACE "([0-9a-f][0-9a-f])" "0x\\1," BODY "${HEX}")
string(REGEX REPLACE "((0x..,){32})" "\\1\n" BODY "${BODY}")
file(WRITE "${OUTPUT}" "#pragma once\n#include <cstddef>\n// generated from ${INPUT}\nstatic const unsigned char kEmbeddedFont[] = {\n${BODY}\n};\nstatic const size_t kEmbeddedFontSize = ${BYTES};\n")
