#define STB_TRUETYPE_IMPLEMENTATION
#include "TextRaster.h"

#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <iterator>

#include "EmbeddedFont.h"

namespace fs = std::filesystem;

namespace lyric
{
std::vector< uint32_t > DecodeUtf8( const std::string& s )
{
	std::vector< uint32_t > out;
	for( size_t i = 0; i < s.size(); )
	{
		unsigned char c = (unsigned char)s[ i ];
		uint32_t cp;
		int n;
		if( c < 0x80 ) { cp = c; n = 1; }
		else if( ( c >> 5 ) == 6 ) { cp = c & 0x1F; n = 2; }
		else if( ( c >> 4 ) == 14 ) { cp = c & 0x0F; n = 3; }
		else if( ( c >> 3 ) == 30 ) { cp = c & 0x07; n = 4; }
		else { ++i; continue; }
		if( i + n > s.size() ) break;
		for( int k = 1; k < n; ++k ) cp = ( cp << 6 ) | ( (unsigned char)s[ i + k ] & 0x3F );
		out.push_back( cp );
		i += n;
	}
	return out;
}

static std::string EncodeUtf8( const std::vector< uint32_t >& cps )
{
	std::string s;
	for( uint32_t c : cps )
	{
		if( c < 0x80 ) s += (char)c;
		else if( c < 0x800 ) { s += (char)( 0xC0 | ( c >> 6 ) ); s += (char)( 0x80 | ( c & 0x3F ) ); }
		else if( c < 0x10000 ) { s += (char)( 0xE0 | ( c >> 12 ) ); s += (char)( 0x80 | ( ( c >> 6 ) & 0x3F ) ); s += (char)( 0x80 | ( c & 0x3F ) ); }
		else { s += (char)( 0xF0 | ( c >> 18 ) ); s += (char)( 0x80 | ( ( c >> 12 ) & 0x3F ) ); s += (char)( 0x80 | ( ( c >> 6 ) & 0x3F ) ); s += (char)( 0x80 | ( c & 0x3F ) ); }
	}
	return s;
}

std::string ToUpperAscii( const std::string& s )
{
	auto cps = DecodeUtf8( s );
	for( auto& c : cps )
		if( ( c >= 'a' && c <= 'z' ) || ( c >= 0xE0 && c <= 0xFE && c != 0xF7 ) ) c -= 0x20;
	return EncodeUtf8( cps );
}
std::string ToLowerAscii( const std::string& s )
{
	auto cps = DecodeUtf8( s );
	for( auto& c : cps )
		if( ( c >= 'A' && c <= 'Z' ) || ( c >= 0xC0 && c <= 0xDE && c != 0xD7 ) ) c += 0x20;
	return EncodeUtf8( cps );
}

static std::string Lower( std::string s )
{
	for( auto& c : s ) c = (char)std::tolower( (unsigned char)c );
	return s;
}

static std::string NameString( const stbtt_fontinfo& info, int nameId )
{
	int len         = 0;
	const char* p   = stbtt_GetFontNameString( &info, &len, STBTT_PLATFORM_ID_MICROSOFT, STBTT_MS_EID_UNICODE_BMP, STBTT_MS_LANG_ENGLISH, nameId );
	if( p && len > 0 )
	{
		std::vector< uint32_t > cps;
		for( int i = 0; i + 1 < len; i += 2 ) cps.push_back( ( (unsigned char)p[ i ] << 8 ) | (unsigned char)p[ i + 1 ] );
		return EncodeUtf8( cps );
	}
	p = stbtt_GetFontNameString( &info, &len, STBTT_PLATFORM_ID_MAC, STBTT_MAC_EID_ROMAN, STBTT_MAC_LANG_ENGLISH, nameId );
	return p && len > 0 ? std::string( p, len ) : std::string();
}

bool Font::Load( std::vector< unsigned char > bytes )
{
	data = std::move( bytes );
	if( data.size() < 12 ) return false;
	int off = stbtt_GetFontOffsetForIndex( data.data(), 0 );
	if( off < 0 || !stbtt_InitFont( &info, data.data(), off ) ) return false;
	for( int id : { 16, 1 } )
	{
		std::string n = NameString( info, id );
		if( !n.empty() ) names.push_back( Lower( n ) );
	}
	return true;
}

double Font::Advance( const std::string& utf8 ) const
{
	auto cps   = DecodeUtf8( utf8 );
	double sum = 0;
	for( size_t i = 0; i < cps.size(); ++i )
	{
		int adv, lsb;
		stbtt_GetCodepointHMetrics( &info, (int)cps[ i ], &adv, &lsb );
		sum += adv;
		if( i + 1 < cps.size() ) sum += stbtt_GetCodepointKernAdvance( &info, (int)cps[ i ], (int)cps[ i + 1 ] );
	}
	return sum * stbtt_ScaleForMappingEmToPixels( &info, 1.0f );
}

// ------------------------------------------------------------------ library

FontLibrary& FontLibrary::Get()
{
	static FontLibrary lib;
	return lib;
}

std::string FontLibrary::DefaultFolder()
{
#if defined( _WIN32 )
	const char* home = std::getenv( "USERPROFILE" );
#else
	const char* home = std::getenv( "HOME" );
#endif
	return std::string( home ? home : "." ) + "/Documents/Lyric Visualizer/Fonts";
}

void FontLibrary::SetFolder( const std::string& f )
{
	std::lock_guard< std::mutex > lock( mutex );
	if( f != folder ) { folder = f; scanned = false; }
}

void FontLibrary::Rescan()
{
	std::lock_guard< std::mutex > lock( mutex );
	scanned = false;
}

static std::string NameFromFile( const fs::path& p )
{
	std::string stem = p.stem().string(), out;
	for( char c : stem ) out += ( c == '-' || c == '_' ) ? ' ' : c;
	while( !out.empty() && out.back() == ' ' ) out.pop_back();
	return Lower( out );
}

void FontLibrary::ScanLocked()
{
	scanned = true;
	if( folder.empty() ) folder = DefaultFolder();
	files.clear();
	std::error_code ec;
	if( !fs::exists( folder, ec ) ) return;
	for( auto& e : fs::directory_iterator( folder, ec ) )
	{
		std::string ext = Lower( e.path().extension().string() );
		if( ext != ".ttf" && ext != ".otf" ) continue;
		std::string path = e.path().string();
		files.emplace( NameFromFile( e.path() ), path );
		// read the font's own family names (so "Bebas Neue" finds BebasNeue.ttf)
		std::ifstream in( path, std::ios::binary );
		std::vector< unsigned char > bytes( ( std::istreambuf_iterator< char >( in ) ), std::istreambuf_iterator< char >() );
		auto f = std::make_shared< Font >();
		if( f->Load( std::move( bytes ) ) )
			for( auto& n : f->names ) files.emplace( n, path );
	}
}

std::shared_ptr< Font > FontLibrary::Find( const std::string& name )
{
	std::lock_guard< std::mutex > lock( mutex );
	if( !fallback )
	{
		fallback = std::make_shared< Font >();
		fallback->Load( std::vector< unsigned char >( kEmbeddedFont, kEmbeddedFont + kEmbeddedFontSize ) );
	}
	if( !scanned ) { ScanLocked(); loaded.clear(); }
	std::string key = Lower( name );
	auto hit        = loaded.find( key );
	if( hit != loaded.end() ) return hit->second;
	auto f = files.find( key );
	if( f == files.end() )
	{
		// a font sent from the phone after we scanned: look again (at most once per name)
		ScanLocked();
		f = files.find( key );
	}
	std::shared_ptr< Font > font = fallback;
	if( f != files.end() )
	{
		std::ifstream in( f->second, std::ios::binary );
		std::vector< unsigned char > bytes( ( std::istreambuf_iterator< char >( in ) ), std::istreambuf_iterator< char >() );
		auto ff = std::make_shared< Font >();
		if( ff->Load( std::move( bytes ) ) ) font = ff;
	}
	loaded[ key ] = font;
	return font;
}

std::vector< std::string > FontLibrary::Names()
{
	std::lock_guard< std::mutex > lock( mutex );
	if( !scanned ) ScanLocked();
	std::vector< std::string > out;
	for( auto& kv : files ) out.push_back( kv.first );
	return out;
}

// ------------------------------------------------------------------ raster

void CardRaster::Build( const Font& font, const std::vector< std::string >& texts, const Layout& layout, int frameW, int frameH )
{
	W = frameW;
	H = frameH;
	words.assign( texts.size(), WordBitmap() );
	float scale = stbtt_ScaleForMappingEmToPixels( &font.info, layout.size );
	for( auto& line : layout.lines )
	{
		float baseline = H / 2.0f + line.y + kBaselineShift * layout.size;
		for( auto& lw : line.words )
		{
			auto cps = DecodeUtf8( texts[ lw.i ] );
			// pass 1: bounds
			struct G { int cp, x0, y0, x1, y1; float px; };
			std::vector< G > glyphs;
			float pen = W / 2.0f + lw.x;
			int bx0 = 1 << 30, by0 = 1 << 30, bx1 = -( 1 << 30 ), by1 = -( 1 << 30 );
			for( size_t k = 0; k < cps.size(); ++k )
			{
				G g{ (int)cps[ k ], 0, 0, 0, 0, pen };
				float fx = pen - std::floor( pen );
				stbtt_GetCodepointBitmapBoxSubpixel( &font.info, g.cp, scale, scale, fx, 0, &g.x0, &g.y0, &g.x1, &g.y1 );
				int ox = (int)std::floor( pen );
				int oy = (int)std::floor( baseline );
				g.x0 += ox; g.x1 += ox; g.y0 += oy; g.y1 += oy;
				if( g.x1 > g.x0 && g.y1 > g.y0 )
				{
					bx0 = std::min( bx0, g.x0 ); by0 = std::min( by0, g.y0 );
					bx1 = std::max( bx1, g.x1 ); by1 = std::max( by1, g.y1 );
				}
				glyphs.push_back( g );
				int adv, lsb;
				stbtt_GetCodepointHMetrics( &font.info, g.cp, &adv, &lsb );
				pen += adv * scale;
				if( k + 1 < cps.size() ) pen += scale * stbtt_GetCodepointKernAdvance( &font.info, g.cp, (int)cps[ k + 1 ] );
			}
			WordBitmap& wb = words[ lw.i ];
			if( bx1 <= bx0 ) continue;
			wb.x = bx0; wb.y = by0; wb.w = bx1 - bx0; wb.h = by1 - by0;
			wb.a.assign( (size_t)wb.w * wb.h, 0 );
			std::vector< uint8_t > tmp;
			for( auto& g : glyphs )
			{
				int gw = g.x1 - g.x0, gh = g.y1 - g.y0;
				if( gw <= 0 || gh <= 0 ) continue;
				tmp.assign( (size_t)gw * gh, 0 );
				float fx = g.px - std::floor( g.px );
				stbtt_MakeCodepointBitmapSubpixel( &font.info, tmp.data(), gw, gh, gw, scale, scale, fx, 0, g.cp );
				for( int y = 0; y < gh; ++y )
					for( int x = 0; x < gw; ++x )
					{
						uint8_t& d = wb.a[ (size_t)( g.y0 - by0 + y ) * wb.w + ( g.x0 - bx0 + x ) ];
						d          = (uint8_t)std::min( 255, d + tmp[ (size_t)y * gw + x ] );
					}
			}
		}
	}
}

void CardRaster::Compose( const std::vector< float >& alpha, const std::vector< std::array< float, 3 > >& rgb, std::vector< uint8_t >& out ) const
{
	out.assign( (size_t)W * H * 4, 0 );
	for( size_t i = 0; i < words.size(); ++i )
	{
		const WordBitmap& wb = words[ i ];
		float a              = i < alpha.size() ? alpha[ i ] : 1.0f;
		if( a <= 0.001f || wb.w == 0 ) continue;
		std::array< float, 3 > c = i < rgb.size() ? rgb[ i ] : std::array< float, 3 >{ 1, 1, 1 };
		for( int y = 0; y < wb.h; ++y )
		{
			int fy = wb.y + y;
			if( fy < 0 || fy >= H ) continue;
			// OpenGL textures start at the bottom row
			uint8_t* row = &out[ (size_t)( H - 1 - fy ) * W * 4 ];
			for( int x = 0; x < wb.w; ++x )
			{
				int fx = wb.x + x;
				if( fx < 0 || fx >= W ) continue;
				float cov = wb.a[ (size_t)y * wb.w + x ] / 255.0f * a;
				if( cov <= 0 ) continue;
				uint8_t* p = row + fx * 4;
				// premultiplied "over"
				float inv = 1.0f - cov;
				p[ 0 ]    = (uint8_t)std::lround( c[ 0 ] * cov * 255 + p[ 0 ] * inv );
				p[ 1 ]    = (uint8_t)std::lround( c[ 1 ] * cov * 255 + p[ 1 ] * inv );
				p[ 2 ]    = (uint8_t)std::lround( c[ 2 ] * cov * 255 + p[ 2 ] * inv );
				p[ 3 ]    = (uint8_t)std::lround( cov * 255 + p[ 3 ] * inv );
			}
		}
	}
}

}// namespace lyric
