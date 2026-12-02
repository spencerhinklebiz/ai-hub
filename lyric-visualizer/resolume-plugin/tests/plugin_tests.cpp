// Plugin core tests (no OpenGL): OSC parsing, state, fonts, layout parity, text raster.
// Usage: plugin_tests <fonts dir> <layout cases file (from tests/cases_to_text.py)> [out.pgm]
#include <algorithm>
#include <cassert>
#include <chrono>
#include <map>
#include <thread>
#include <cmath>
#include <cstdio>
#include <fstream>
#include <iostream>
#include <sstream>

#include "Layout.h"
#include "LyricLink.h"
#include "Motion.h"
#include "TextRaster.h"

using namespace lyric;
static int failures = 0;
#define CHECK( c ) do { if( !( c ) ) { std::cerr << "FAIL " << __LINE__ << ": " #c "\n"; ++failures; } } while( 0 )

static OscMessage Msg( const std::string& addr, std::vector< OscArg > args )
{
	auto b = BuildOsc( addr, args );
	std::vector< OscMessage > out;
	bool ok = ParseOsc( b.data(), b.size(), out );
	CHECK( ok && out.size() == 1 );
	return out.empty() ? OscMessage{} : out[ 0 ];
}
static OscArg S( const std::string& s ) { OscArg a; a.type = 's'; a.s = s; return a; }
static OscArg I( int i ) { OscArg a; a.type = 'i'; a.i = i; return a; }
static OscArg F( float f ) { OscArg a; a.type = 'f'; a.f = f; return a; }

int main( int argc, char** argv )
{
	// --- OSC round trip + state
	LyricState st;
	CHECK( ApplyMessage( st, Msg( "/lyric/card", { S( "3" ), S( "we were burning" ), S( "Anton" ), S( "phrase" ), S( "001" ) } ), 10.0 ) );
	CHECK( st.hasCard && st.words.size() == 3 && st.words[ 2 ] == "burning" && st.emph[ 2 ] && !st.emph[ 0 ] );
	uint64_t cv = st.cardVersion;
	ApplyMessage( st, Msg( "/lyric/word", { I( 1 ) } ), 10.5 );
	CHECK( st.word == 1 && st.wordTimes[ 1 ] == 10.5 );
	// the bridge repeating the same card must not restart it
	ApplyMessage( st, Msg( "/lyric/card", { S( "3" ), S( "we were burning" ), S( "Anton" ), S( "phrase" ), S( "001" ) } ), 12.0 );
	CHECK( st.cardTime == 10.0 && st.word == 1 && st.cardVersion == cv );
	ApplyMessage( st, Msg( "/lyric/style", { S( "upper" ), S( "karaoke" ), S( "fade" ), S( "#ff0000" ), S( "#00ff00" ), F( 0.8f ), F( 0.2f ), F( 0 ), F( 0.07f ) } ), 13.0 );
	CHECK( st.style.motion == "center" );// a 0.1 bridge sends 9 args
	CHECK( st.style.reveal == "karaoke" && std::fabs( st.style.size - 0.8f ) < 1e-6 && st.cardVersion == cv + 1 );
	ApplyMessage( st, Msg( "/lyric/clear", {} ), 14.0 );
	CHECK( !st.hasCard );
	CHECK( !ApplyMessage( st, Msg( "/other", {} ), 0 ) );
	{
		// a bundle with two messages, and junk
		auto a = BuildOsc( "/lyric/level", { F( 0.5f ) } ), b = BuildOsc( "/lyric/word", { I( 0 ) } );
		std::vector< uint8_t > bundle = { '#', 'b', 'u', 'n', 'd', 'l', 'e', 0, 0, 0, 0, 0, 0, 0, 0, 1 };
		for( auto* m : { &a, &b } )
		{
			uint32_t n = (uint32_t)m->size();
			for( int k = 3; k >= 0; --k ) bundle.push_back( uint8_t( n >> ( k * 8 ) ) );
			bundle.insert( bundle.end(), m->begin(), m->end() );
		}
		std::vector< OscMessage > out;
		CHECK( ParseOsc( bundle.data(), bundle.size(), out ) && out.size() == 2 && out[ 0 ].args[ 0 ].f == 0.5f );
		uint8_t junk[] = { '/', 'x', 0 };
		out.clear();
		CHECK( !ParseOsc( junk, sizeof( junk ), out ) );
	}

	// --- case conversion
	CHECK( ToUpperAscii( "café" ) == "CAFÉ" && ToLowerAscii( "ÉTÉ" ) == "été" );

	// --- fonts
	if( argc > 1 ) FontLibrary::Get().SetFolder( argv[ 1 ] );
	auto bebas = FontLibrary::Get().Find( "Bebas Neue" );
	auto play  = FontLibrary::Get().Find( "playfair display" );
	auto none  = FontLibrary::Get().Find( "No Such Font" );
	CHECK( bebas && play && none && bebas != play );
	CHECK( std::find( bebas->names.begin(), bebas->names.end(), "bebas neue" ) != bebas->names.end() );
	CHECK( none->Advance( "A" ) > 0 );// built-in fallback works
	double w = bebas->Advance( "HELLO" );
	CHECK( w > 1.0 && w < 4.0 );

	// --- layout parity with the JS reference
	if( argc > 2 )
	{
		std::ifstream in( argv[ 2 ] );
		std::string line;
		int cases = 0;
		while( std::getline( in, line ) )
		{
			// name|layout|boxW|boxH|scale|words(;)|adv default|adv pairs(ch=v;)|expected size|expected lines (a,b;c)
			std::vector< std::string > f;
			std::stringstream ss( line );
			std::string part;
			while( std::getline( ss, part, '|' ) ) f.push_back( part );
			if( f.size() < 10 ) continue;
			std::vector< std::string > words;
			std::stringstream ws( f[ 5 ] );
			while( std::getline( ws, part, ';' ) ) words.push_back( part );
			double def = std::stod( f[ 6 ] );
			std::map< char, double > adv;
			std::stringstream as( f[ 7 ] );
			while( std::getline( as, part, ';' ) )
				if( part.size() > 2 ) adv[ part[ 0 ] ] = std::stod( part.substr( 2 ) );
			auto measure = [&]( const std::string& t ) { double s = 0; for( char c : t ) s += adv.count( c ) ? adv[ c ] : def; return s; };
			auto L = LayoutCard( words, f[ 1 ], measure, std::stod( f[ 2 ] ), std::stod( f[ 3 ] ), std::stod( f[ 4 ] ) );
			std::string got;
			for( size_t k = 0; k < L.lines.size(); ++k )
			{
				if( k ) got += ";";
				for( size_t m = 0; m < L.lines[ k ].words.size(); ++m ) got += ( m ? "," : "" ) + std::to_string( L.lines[ k ].words[ m ].i );
			}
			bool ok = got == f[ 9 ] && std::fabs( L.size - std::stod( f[ 8 ] ) ) < 1e-2;
			if( !ok ) std::cerr << "layout case '" << f[ 0 ] << "': got " << got << " size " << L.size << ", want " << f[ 9 ] << " size " << f[ 8 ] << "\n";
			CHECK( ok );
			++cases;
		}
		CHECK( cases >= 5 );
	}

	// --- raster: a word card fills the frame, centred, premultiplied
	{
		const int W = 640, H = 360;
		std::vector< std::string > texts = { "HOLD" };
		auto anton = FontLibrary::Get().Find( "Anton" );
		auto L     = LayoutCard( texts, "word", Measurer( *anton ), W * 0.86, H * 0.86, 0.9 );
		CardRaster r;
		r.Build( *anton, texts, L, W, H );
		std::vector< uint8_t > px;
		r.Compose( { 1.f }, { { 1.f, 0.82f, 0.25f } }, px );
		int minx = W, maxx = 0, miny = H, maxy = 0, solid = 0;
		bool premul = true;
		for( int y = 0; y < H; ++y )
			for( int x = 0; x < W; ++x )
			{
				const uint8_t* p = &px[ ( (size_t)y * W + x ) * 4 ];
				if( p[ 0 ] > p[ 3 ] + 1 ) premul = false;
				if( p[ 3 ] > 128 ) { ++solid; minx = std::min( minx, x ); maxx = std::max( maxx, x ); miny = std::min( miny, y ); maxy = std::max( maxy, y ); }
			}
		CHECK( premul && solid > 5000 );
		CHECK( std::abs( ( minx + maxx ) / 2 - W / 2 ) < 12 );
		CHECK( std::abs( ( miny + maxy ) / 2 - H / 2 ) < H / 6 );
		CHECK( ( maxy - miny ) > H * 0.4 );
		if( argc > 3 )
		{
			// image for eyeballing (flip rows back: the buffer is bottom-up for OpenGL)
			std::ofstream o( argv[ 3 ], std::ios::binary );
			o << "P5\n" << W << " " << H << "\n255\n";
			for( int y = H - 1; y >= 0; --y )
				for( int x = 0; x < W; ++x ) o.put( (char)px[ ( (size_t)y * W + x ) * 4 + 3 ] );
		}
		// build reveal: hidden words leave no pixels
		std::vector< std::string > t2 = { "WE", "BURN" };
		auto L2                       = LayoutCard( t2, "phrase", Measurer( *anton ), W * 0.86, H * 0.86 );
		r.Build( *anton, t2, L2, W, H );
		r.Compose( { 0.f, 0.f }, { { 1, 1, 1 }, { 1, 1, 1 } }, px );
		bool empty = true;
		for( auto v : px ) if( v ) { empty = false; break; }
		CHECK( empty );
	}

	// --- UDP: a real datagram reaches the shared listener
	{
		auto link  = LyricLink::Acquire( 47400 );
		auto link2 = LyricLink::Acquire( 47400 );
		CHECK( link == link2 && link->Listening() );
		link->Send( "127.0.0.1:47400", "/lyric/card", { S( "9" ), S( "hello world" ), S( "Inter" ), S( "phrase" ), S( "00" ) } );
		for( int k = 0; k < 250 && link->Snapshot().words.size() != 2; ++k ) std::this_thread::sleep_for( std::chrono::milliseconds( 20 ) );
		auto s = link->Snapshot();
		CHECK( s.words.size() == 2 && s.font == "Inter" );
	}

	// --- the bridge's real datagrams (python-osc), written by tests/run_tests.py
	if( argc > 4 )
	{
		std::ifstream in( argv[ 4 ], std::ios::binary );
		std::vector< uint8_t > all( ( std::istreambuf_iterator< char >( in ) ), std::istreambuf_iterator< char >() );
		LyricState b;
		size_t pos = 0;
		while( pos + 4 <= all.size() )
		{
			uint32_t n = ( all[ pos ] << 24 ) | ( all[ pos + 1 ] << 16 ) | ( all[ pos + 2 ] << 8 ) | all[ pos + 3 ];
			pos += 4;
			std::vector< OscMessage > msgs;
			CHECK( ParseOsc( all.data() + pos, n, msgs ) );
			for( auto& m : msgs ) CHECK( ApplyMessage( b, m, 1.0 ) );
			pos += n;
		}
		CHECK( b.hasCard && b.words.size() == 3 && b.words[ 0 ] == "Don't" && b.font == "Permanent Marker" && b.layout == "phrase" );
		CHECK( b.emph.size() == 3 && b.emph[ 2 ] && b.word == 1 );
		CHECK( b.style.reveal == "karaoke" && std::fabs( b.style.size - 0.75f ) < 1e-6 && b.style.accent == "#ff00aa" );
		CHECK( std::fabs( b.level - 0.25f ) < 1e-6 );
		CHECK( b.style.motion == "kinetic" );
	}

	// --- kinetic placement matches the web app (shared/motion_cases.json via run_tests.py)
	if( argc > 5 )
	{
		std::ifstream in( argv[ 5 ] );
		std::string id, layout;
		double sc, dx, dy, rot;
		int n = 0;
		while( in >> id >> layout >> sc >> dx >> dy >> rot )
		{
			auto m = MotionFor( id, layout, "kinetic" );
			CHECK( std::fabs( m.scale - sc ) < 1e-12 && std::fabs( m.dx - dx ) < 1e-12 && std::fabs( m.dy - dy ) < 1e-12 && std::fabs( m.rot - rot ) < 1e-12 );
			++n;
		}
		CHECK( n >= 5 );
	}
	{
		auto c = MotionFor( "7", "word", "center" );
		CHECK( c.scale == 1 && c.dx == 0 && c.dy == 0 && c.rot == 0 );
		// The shader's inverse mapping must undo the canvas transform (centre + T + R(rot) * s * (p - centre), y down).
		const double W = 1920, H = 1080, s = 0.8, rot = 0.09, tx = 55, ty = -31;
		const double px = 700, py = 400;// a text pixel, canvas coordinates
		double qx = ( px - W / 2 ) * s, qy = ( py - H / 2 ) * s;
		double sx = W / 2 + tx + std::cos( rot ) * qx - std::sin( rot ) * qy;
		double sy = H / 2 + ty + std::sin( rot ) * qx + std::cos( rot ) * qy;
		// shader, with uv bottom-up
		double ux = sx / W, uy = 1 - sy / H;
		double ax = ( ux - 0.5 ) * W, ay = -( ( uy - 0.5 ) * H );
		ax -= tx; ay -= ty;
		double cx = ( std::cos( rot ) * ax + std::sin( rot ) * ay ) / s, cy = ( -std::sin( rot ) * ax + std::cos( rot ) * ay ) / s;
		cy = -cy;
		double vx = cx / W + 0.5, vy = cy / H + 0.5;// texture uv, bottom-up
		CHECK( std::fabs( vx - px / W ) < 1e-9 && std::fabs( vy - ( 1 - py / H ) ) < 1e-9 );
	}

	if( failures ) { std::cerr << failures << " check(s) failed\n"; return 1; }
	std::cout << "plugin core tests passed\n";
	return 0;
}
