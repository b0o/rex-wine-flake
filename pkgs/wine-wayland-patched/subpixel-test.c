#define COBJMACROS
#include <windows.h>
#include <shellapi.h>
#include <initguid.h>
#include <dwrite_2.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>

static void check(HRESULT hr, const char *what)
{
	if (SUCCEEDED(hr)) return;
	printf("%s failed: %#lx\n", what, (unsigned long)hr);
	exit(2);
}

static double ink_center(IDWriteFactory2 *factory, IDWriteFontFace *face, UINT16 glyph, float size,
	float x, DWRITE_RENDERING_MODE mode)
{
	DWRITE_GLYPH_RUN run = {
		.fontFace = face,
		.fontEmSize = size,
		.glyphCount = 1,
		.glyphIndices = &glyph,
	};
	IDWriteGlyphRunAnalysis *analysis;
	check(IDWriteFactory2_CreateGlyphRunAnalysis(factory, &run, NULL, mode,
		      DWRITE_MEASURING_MODE_NATURAL, DWRITE_GRID_FIT_MODE_ENABLED,
		      DWRITE_TEXT_ANTIALIAS_MODE_CLEARTYPE, x, 0.0f, &analysis),
		"CreateGlyphRunAnalysis");

	RECT box;
	check(IDWriteGlyphRunAnalysis_GetAlphaTextureBounds(
		      analysis, DWRITE_TEXTURE_CLEARTYPE_3x1, &box),
		"GetAlphaTextureBounds");
	int width = box.right - box.left, height = box.bottom - box.top;
	UINT32 bytes = width * height * 3;
	BYTE *alpha = calloc(1, bytes);
	check(IDWriteGlyphRunAnalysis_CreateAlphaTexture(
		      analysis, DWRITE_TEXTURE_CLEARTYPE_3x1, &box, alpha, bytes),
		"CreateAlphaTexture");
	IDWriteGlyphRunAnalysis_Release(analysis);

	double sum = 0, weighted = 0;
	for (int i = 0; i < width * height; i++) {
		double ink = alpha[i * 3] + alpha[i * 3 + 1] + alpha[i * 3 + 2];
		sum += ink;
		weighted += ink * (box.left + i % width + 0.5);
	}
	free(alpha);
	if (sum == 0) {
		printf("the glyph has no ink\n");
		exit(2);
	}
	return weighted / sum;
}

int main(void)
{
	int argc;
	WCHAR **argv = CommandLineToArgvW(GetCommandLineW(), &argc);
	if (argc != 2) return 2;

	IDWriteFactory2 *factory;
	check(DWriteCreateFactory(
		      DWRITE_FACTORY_TYPE_SHARED, &IID_IDWriteFactory2, (IUnknown **)&factory),
		"DWriteCreateFactory");
	IDWriteFontFile *file;
	check(IDWriteFactory2_CreateFontFileReference(factory, argv[1], NULL, &file),
		"CreateFontFileReference");
	IDWriteFontFace *face;
	check(IDWriteFactory2_CreateFontFace(factory, DWRITE_FONT_FACE_TYPE_TRUETYPE, 1, &file, 0,
		      DWRITE_FONT_SIMULATIONS_NONE, &face),
		"CreateFontFace");

	static const struct {
		DWRITE_RENDERING_MODE mode;
		const char *name;
		BOOL fractional;
	} modes[] = {
		{DWRITE_RENDERING_MODE_NATURAL_SYMMETRIC, "natural symmetric", TRUE},
		{DWRITE_RENDERING_MODE_NATURAL, "natural", TRUE},
		{DWRITE_RENDERING_MODE_GDI_NATURAL, "GDI natural", FALSE},
	};
	static const float positions[] = {0.25f, 0.5f, 0.75f, 1.0f, 3.5f, -0.25f};
	static const UINT32 letters[] = {'i', 'n', 'T'};
	int failures = 0;

	for (int m = 0; m < ARRAYSIZE(modes); m++) {
		for (int l = 0; l < ARRAYSIZE(letters); l++) {
			UINT16 glyph;
			check(IDWriteFontFace_GetGlyphIndices(face, &letters[l], 1, &glyph),
				"GetGlyphIndices");
			double start =
				ink_center(factory, face, glyph, 200.0f, 0.0f, modes[m].mode);
			for (int p = 0; p < ARRAYSIZE(positions); p++) {
				double want =
					modes[m].fractional ? positions[p] : truncf(positions[p]);
				double got = ink_center(factory, face, glyph, 200.0f, positions[p],
						     modes[m].mode) -
					start;
				BOOL ok = fabs(got - want) < 0.02;
				if (!ok) failures++;
				printf("%s %c at %5.2f: moved %5.2f, expected %5.2f%s\n",
					modes[m].name, (char)letters[l], positions[p], got, want,
					ok ? "" : " FAIL");
			}
			for (float size = 16.0f; size <= 28.0f; size += 2.0f) {
				double want = start * size / 200.0;
				double got =
					ink_center(factory, face, glyph, size, 0.0f, modes[m].mode);
				BOOL ok = fabs(got - want) < 0.15;
				if (!ok) failures++;
				printf("%s %c at %2.0f px: center %5.2f, expected %5.2f%s\n",
					modes[m].name, (char)letters[l], size, got, want,
					ok ? "" : " FAIL");
			}
		}
	}
	printf("%d failures\n", failures);
	return failures != 0;
}
