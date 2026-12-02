// Fonts and text rasterising for the plugin (CPU side, no OpenGL: unit-testable).
#pragma once
#include <array>
#include <cstdint>
#include <functional>
#include <map>
#include <memory>
#include <mutex>
#include <string>
#include <vector>

#include "Layout.h"
#include "../third_party/stb_truetype.h"

namespace lyric
{
std::vector< uint32_t > DecodeUtf8( const std::string& s );
std::string ToUpperAscii( const std::string& s );// plus common Latin-1 letters
std::string ToLowerAscii( const std::string& s );

struct Font
{
	std::vector< unsigned char > data;
	stbtt_fontinfo info{};
	std::vector< std::string > names;// lower-case family names and file-derived name
	bool Load( std::vector< unsigned char > bytes );
	double Advance( const std::string& utf8 ) const;// width at em size 1 (same as CSS/Skia font size)
};

// Every font in the shared fonts folder, by family name. One per process (shared by all plugin instances).
class FontLibrary
{
public:
	static FontLibrary& Get();
	static std::string DefaultFolder();// ~/Documents/Lyric Visualizer/Fonts
	void SetFolder( const std::string& folder );
	std::shared_ptr< Font > Find( const std::string& name );// never null: falls back to the built-in font
	std::vector< std::string > Names();
	void Rescan();

private:
	std::mutex mutex;
	std::string folder;
	bool scanned = false;
	std::map< std::string, std::string > files;// lower name -> path
	std::map< std::string, std::shared_ptr< Font > > loaded;
	std::shared_ptr< Font > fallback;
	void ScanLocked();
};

struct WordBitmap
{
	int x = 0, y = 0, w = 0, h = 0;// position in the frame (pixels, top-left origin)
	std::vector< uint8_t > a;      // coverage
};

// One card rasterised at a fixed frame size. Compose() blends it with per-word alpha and colour.
class CardRaster
{
public:
	void Build( const Font& font, const std::vector< std::string >& texts, const Layout& layout, int frameW, int frameH );
	// rgb per word 0..1, alpha per word 0..1. Writes premultiplied RGBA8 (frameW*frameH*4), cleared first.
	void Compose( const std::vector< float >& alpha, const std::vector< std::array< float, 3 > >& rgb, std::vector< uint8_t >& out ) const;
	int W = 0, H = 0;
	std::vector< WordBitmap > words;
};

// Measure function for LayoutCard
inline std::function< double( const std::string& ) > Measurer( const Font& f )
{
	return [ &f ]( const std::string& s ) { return f.Advance( s ); };
}

}// namespace lyric
