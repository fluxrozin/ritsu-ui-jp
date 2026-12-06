#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <dwrite_3.h>
#include <wrl/client.h>
#include <cstdio>
#include <cwchar>
#include <stdexcept>
#include <string>
#include <vector>
using Microsoft::WRL::ComPtr;

static void check(HRESULT hr, const char* where) {
    if (FAILED(hr)) {
        std::fprintf(stderr, "%s: HRESULT 0x%08lx\n", where, (unsigned long)hr);
        throw std::runtime_error(where);
    }
}

int wmain(int argc, wchar_t** argv) {
    if (argc != 2) return 2;
    const wchar_t* styles[] = {L"Thin", L"Light", L"DemiLight", L"Regular", L"Medium", L"Bold", L"Black"};
    const unsigned weights[] = {100, 300, 350, 400, 500, 700, 900};
    const wchar_t text[] = L"\u8a2d\u5b9a\u300c\u30e1\u30c3\u30bb\u30fc\u30b8\u300d Account 01 12,480 \u30c4\u30b7\u30bd\u30f3 0O 1Il";
    const UINT32 length = static_cast<UINT32>(std::wcslen(text));

    try {
        ComPtr<IDWriteFactory6> dw;
        check(DWriteCreateFactory(DWRITE_FACTORY_TYPE_ISOLATED, __uuidof(IDWriteFactory6),
              reinterpret_cast<IUnknown**>(dw.GetAddressOf())), "DWriteCreateFactory");
        ComPtr<IDWriteFontSetBuilder1> builder;
        check(dw->CreateFontSetBuilder(&builder), "CreateFontSetBuilder");
        for (const wchar_t* style : styles) {
            const std::wstring path = std::wstring(argv[1]) + L"\\RitsuSansUIJP-" + style + L".ttf";
            ComPtr<IDWriteFontFile> file;
            check(dw->CreateFontFileReference(path.c_str(), nullptr, &file), "CreateFontFileReference");
            check(builder->AddFontFile(file.Get()), "AddFontFile");
            if (!AddFontResourceExW(path.c_str(), FR_PRIVATE | FR_NOT_ENUM, nullptr)) { std::fprintf(stderr, "AddFontResourceExW failed\n"); return 1; }
        }
        ComPtr<IDWriteFontSet> set;
        check(builder->CreateFontSet(&set), "CreateFontSet");
        HDC dc = CreateCompatibleDC(nullptr);
        if (!dc) return 1;
        bool mismatch = false;
        std::printf("model,dpi,px,weight,dwrite_weight,dwrite_width,dwrite_line_height,gdi_weight,gdi_width,gdi_line_height,gdi_missing\n");
        for (auto model : {DWRITE_FONT_FAMILY_MODEL_WEIGHT_STRETCH_STYLE, DWRITE_FONT_FAMILY_MODEL_TYPOGRAPHIC}) {
            ComPtr<IDWriteFontCollection2> collection;
            check(dw->CreateFontCollectionFromFontSet(set.Get(), model, &collection), "CreateFontCollectionFromFontSet");
            UINT32 family_index = 0;
            BOOL exists = FALSE;
            check(collection->FindFamilyName(L"Ritsu Sans UI JP", &family_index, &exists), "FindFamilyName");
            if (!exists) { std::fprintf(stderr, "DWrite family not found\n"); return 1; }
            ComPtr<IDWriteFontFamily> family;
            check(collection->GetFontFamily(family_index, &family), "GetFontFamily");
            for (int dpi : {96, 120, 144}) for (int pixels : {12, 14, 16}) for (unsigned i = 0; i < 7; ++i) {
                const auto weight = static_cast<DWRITE_FONT_WEIGHT>(weights[i]);
                ComPtr<IDWriteFont> match;
                check(family->GetFirstMatchingFont(weight, DWRITE_FONT_STRETCH_NORMAL, DWRITE_FONT_STYLE_NORMAL, &match), "GetFirstMatchingFont");
                ComPtr<IDWriteTextFormat> format;
                check(dw->CreateTextFormat(L"Ritsu Sans UI JP", collection.Get(), weight,
                    DWRITE_FONT_STYLE_NORMAL, DWRITE_FONT_STRETCH_NORMAL, float(pixels), L"ja-JP", &format), "CreateTextFormat");
                ComPtr<IDWriteTextLayout> layout;
                check(dw->CreateGdiCompatibleTextLayout(text, length, format.Get(), 2048, 100,
                    dpi / 96.0f, nullptr, TRUE, &layout), "CreateGdiCompatibleTextLayout");
                DWRITE_TEXT_METRICS metrics{};
                check(layout->GetMetrics(&metrics), "GetMetrics");

                std::wstring name = L"Ritsu Sans UI JP";
                std::wstring local_name = L"\u5f8b\u30b4\u30b7\u30c3\u30af UI";
                if (weights[i] != 400 && weights[i] != 700) {
                    name += std::wstring(L" ") + styles[i];
                    local_name += std::wstring(L" ") + styles[i];
                }
                HFONT gdi = CreateFontW(-MulDiv(pixels, dpi, 96), 0, 0, 0, weights[i],
                    FALSE, FALSE, FALSE, DEFAULT_CHARSET, OUT_TT_ONLY_PRECIS, CLIP_DEFAULT_PRECIS,
                    CLEARTYPE_QUALITY, DEFAULT_PITCH, name.c_str());
                HGDIOBJ previous = SelectObject(dc, gdi);
                wchar_t selected[128]{};
                SIZE size{};
                TEXTMETRICW tm{};
                std::vector<WORD> glyphs(length);
                if (GetTextFaceW(dc, 128, selected) <= 0 ||
                    (name != selected && local_name != selected) || !GetTextMetricsW(dc, &tm) ||
                    !GetTextExtentPoint32W(dc, text, length, &size) ||
                    GetGlyphIndicesW(dc, text, length, glyphs.data(), GGI_MARK_NONEXISTING_GLYPHS) == GDI_ERROR) {
                    std::fwprintf(stderr, L"GDI face selection or measurement failed: requested %ls, got %ls\n", name.c_str(), selected);
                    return 1;
                }
                unsigned missing = 0;
                for (WORD glyph : glyphs) if (glyph == 0xffff) ++missing;
                SelectObject(dc, previous);
                DeleteObject(gdi);
                std::printf("%s,%d,%d,%u,%d,%.3f,%.3f,%ld,%ld,%ld,%u\n",
                    model == DWRITE_FONT_FAMILY_MODEL_TYPOGRAPHIC ? "typographic" : "weight-stretch-style", dpi, pixels, weights[i], match->GetWeight(), metrics.width, metrics.height,
                    tm.tmWeight, size.cx, tm.tmHeight, missing);
                mismatch |= missing || match->GetWeight() != weight || tm.tmWeight != LONG(weight);
            }
        }
        DeleteDC(dc);
        return mismatch ? 1 : 0;
    } catch (const std::exception&) { return 1; }
}
