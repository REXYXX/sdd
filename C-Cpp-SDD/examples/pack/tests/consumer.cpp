// This translation unit sees only the public C header and the standard library.
#include <pack.h>
#include <array>
#include <cstdio>
#include <string_view>

int main(int argc, char** argv) {
    if (argc != 2) return 2;
    const std::string_view id = argv[1];
    std::array<uint8_t, 256> in{};
    in[0] = 0x10;
    in[1] = 0x20;
    in[254] = 0x7E;
    std::array<uint8_t, 258> out{};
    out.fill(0xCC);
    auto expected = out;
    uint8_t* const dst = out.data() + 1;  // Leave a guard byte on both sides.
    pack_status actual;
    pack_status want;
    if (id == "B01") {
        actual = pack_bytes(in.data(), 2, dst, 3);
        want = PACK_OK;
        expected[1] = 2; expected[2] = 0x10; expected[3] = 0x20;
    } else if (id == "B02") {
        actual = pack_bytes(in.data(), 2, dst, 2);
        want = PACK_SPACE;
    } else if (id == "B03") {
        actual = pack_bytes(nullptr, 0, dst, 1);
        want = PACK_OK;
        expected[1] = 0;
    } else if (id == "B04") {
        actual = pack_bytes(nullptr, 1, dst, 0);
        want = PACK_POINTER;
    } else if (id == "B05") {
        actual = pack_bytes(in.data(), 2, nullptr, 3);
        want = PACK_POINTER;
    } else if (id == "B06") {
        actual = pack_bytes(in.data(), 255, dst, 256);
        want = PACK_OK;
        expected[1] = 0xFF;
        for (size_t i = 0; i < 255; ++i) expected[i + 2] = in[i];
    } else if (id == "B07") {
        actual = pack_bytes(in.data(), 256, dst, 1);
        want = PACK_LENGTH;
    } else if (id == "B08") {
        actual = pack_bytes(in.data(), 2, dst, 6);
        want = PACK_OK;
        expected[1] = 2; expected[2] = 0x10; expected[3] = 0x20;
    } else if (id == "B09") {
        actual = pack_bytes(nullptr, 0, dst, 0);
        want = PACK_SPACE;
    } else {
        return 2;
    }
    if (actual == want && out == expected) return 0;
    std::fprintf(stderr, "%s: expected=%d actual=%d output_matches=%d\n",
                 argv[1], static_cast<int>(want), static_cast<int>(actual), out == expected);
    return 1;
}
