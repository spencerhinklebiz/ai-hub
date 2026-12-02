// Lyric Visualizer — Resolume (FFGL 2) source plugin.
// Draws the lyrics sent by the Lyric Visualizer app (through the bridge) with a transparent background.
#include "LyricSource.h"
#include "Motion.h"

#include <algorithm>
#include <cmath>
#include <cstdlib>
#include <cstring>

using namespace ffglex;

enum Param : FFUInt32
{
	P_FONT,
	P_SIZE,
	P_CASE,
	P_ANIM,
	P_REVEAL,
	P_PULSE,
	P_APP_COLORS,
	P_RED,
	P_GREEN,
	P_BLUE,
	P_NEXT,
	P_BACK,
	P_TAP,
	P_PLAY,
	P_STATUS,
	P_PORT,
	P_BRIDGE,
	// added in 0.2 (appended so saved compositions keep their values)
	P_HIDE,
	P_SONG_NEXT,
	P_SONG_PREV,
	P_MOTION,
	P_PULSE_SOURCE,
};

static const char* kFonts[] = { "From app", "Anton", "Bebas Neue", "Archivo Black", "Bungee", "Rubik Mono One", "Monoton",
	                            "Oswald", "Inter", "Playfair Display", "Abril Fatface", "Righteous", "Space Mono",
	                            "Permanent Marker", "Caveat", "Pacifico", "Press Start 2P" };
static const int kFontCount = sizeof( kFonts ) / sizeof( kFonts[ 0 ] );
static const char* kCases[]   = { "From app", "UPPERCASE", "As written", "lowercase" };
static const char* kCaseIds[] = { "", "upper", "asis", "lower" };
static const char* kAnims[]   = { "From app", "Pop", "Fade", "Slide", "Zoom", "Cut" };
static const char* kAnimIds[] = { "", "pop", "fade", "slide", "zoom", "none" };
static const char* kReveals[] = { "From app", "As sung", "All, sung lit", "All at once" };
static const char* kRevealIds[] = { "", "build", "karaoke", "all" };
static const char* kMotions[]    = { "From app", "Centred", "Kinetic" };
static const char* kMotionIds[]  = { "", "center", "kinetic" };
static const char* kPulseSources[] = { "App (mic)", "Resolume beat", "Both" };

static CFFGLPluginInfo PluginInfo(
	PluginFactory< LyricSource >,
	"LyVz",
	"Lyric Visualizer",
	2, 1,// FFGL API
	0, 2,// plugin version 0.2
	FF_SOURCE,
	"Song lyrics from the Lyric Visualizer app, one word or a phrase at a time",
	"Lyric Visualizer" );

static const char kVertex[] = R"(#version 410 core
layout( location = 0 ) in vec4 vPosition;
layout( location = 1 ) in vec2 vUV;
out vec2 uv;
void main() { gl_Position = vPosition; uv = vUV; }
)";

// The text texture is premultiplied, rows bottom-up. The card is placed like the app's canvas:
// screen = centre + Translate + Rotate(Rot) * Scale * (text - centre), in pixels with y pointing down.
// We invert that per pixel to find where to sample the text.
static const char kFragment[] = R"(#version 410 core
uniform sampler2D Text;
uniform float Scale;
uniform vec2 Translate;
uniform float Rot;
uniform vec2 Size;
uniform float Alpha;
in vec2 uv;
out vec4 fragColor;
void main()
{
	vec2 q = ( uv - 0.5 ) * Size;
	q.y = -q.y;
	q -= Translate;
	float c = cos( Rot ), s = sin( Rot );
	vec2 t = vec2( c * q.x + s * q.y, -s * q.x + c * q.y ) / Scale;
	t.y = -t.y;
	vec2 p = t / Size + 0.5;
	if( p.x < 0.0 || p.x > 1.0 || p.y < 0.0 || p.y > 1.0 ) { fragColor = vec4( 0.0 ); return; }
	fragColor = texture( Text, p ) * Alpha;
}
)";

static bool ParseHex( const std::string& c, std::array< float, 3 >& out )
{
	std::string h = c;
	if( !h.empty() && h[ 0 ] == '#' ) h = h.substr( 1 );
	if( h.size() == 3 ) h = std::string{ h[ 0 ], h[ 0 ], h[ 1 ], h[ 1 ], h[ 2 ], h[ 2 ] };
	if( h.size() != 6 ) return false;
	char* end = nullptr;
	long v    = std::strtol( h.c_str(), &end, 16 );
	if( *end ) return false;
	out = { ( ( v >> 16 ) & 255 ) / 255.f, ( ( v >> 8 ) & 255 ) / 255.f, ( v & 255 ) / 255.f };
	return true;
}

// 0: the app's mic level, 1: a kick on every Resolume beat, 2: whichever is bigger.
float PulseLevel( float appLevel, int source, float barPhase )
{
	float ph   = barPhase * 4 - std::floor( barPhase * 4 );
	float beat = std::exp( -6.f * ph );
	if( source == 1 ) return beat;
	if( source == 2 ) return std::max( appLevel, beat );
	return appLevel;
}

static float Ease( float x )
{
	x = std::min( 1.f, std::max( 0.f, x ) );
	return 1 - std::pow( 1 - x, 3.f );
}

LyricSource::LyricSource()
{
	SetMinInputs( 0 );
	SetMaxInputs( 0 );

	SetOptionParamInfo( P_FONT, "Font", kFontCount, 0 );
	for( int k = 0; k < kFontCount; ++k ) SetParamElementInfo( P_FONT, k, kFonts[ k ], (float)k );
	SetParamInfo( P_SIZE, "Size", FF_TYPE_STANDARD, 0.5f );
	SetOptionParamInfo( P_CASE, "Letters", 4, 0 );
	for( int k = 0; k < 4; ++k ) SetParamElementInfo( P_CASE, k, kCases[ k ], (float)k );
	SetOptionParamInfo( P_ANIM, "Entrance", 6, 0 );
	for( int k = 0; k < 6; ++k ) SetParamElementInfo( P_ANIM, k, kAnims[ k ], (float)k );
	SetOptionParamInfo( P_REVEAL, "Words appear", 4, 0 );
	for( int k = 0; k < 4; ++k ) SetParamElementInfo( P_REVEAL, k, kReveals[ k ], (float)k );
	SetParamInfo( P_PULSE, "Pulse", FF_TYPE_STANDARD, 0.5f );
	SetParamInfo( P_APP_COLORS, "Colours from app", FF_TYPE_BOOLEAN, true );
	SetParamInfo( P_RED, "Red", FF_TYPE_RED, 1.f );
	SetParamInfo( P_GREEN, "Green", FF_TYPE_GREEN, 1.f );
	SetParamInfo( P_BLUE, "Blue", FF_TYPE_BLUE, 1.f );
	SetParamInfo( P_NEXT, "Next", FF_TYPE_EVENT, false );
	SetParamInfo( P_BACK, "Back", FF_TYPE_EVENT, false );
	SetParamInfo( P_TAP, "Tap next line", FF_TYPE_EVENT, false );
	SetParamInfo( P_PLAY, "Play/Pause", FF_TYPE_EVENT, false );
	SetParamInfo( P_STATUS, "Show status", FF_TYPE_BOOLEAN, true );
	SetParamInfo( P_PORT, "Listen port", FF_TYPE_TEXT, pPort.c_str() );
	SetParamInfo( P_BRIDGE, "Bridge address", FF_TYPE_TEXT, pBridge.c_str() );
	SetParamInfo( P_HIDE, "Hide lyrics", FF_TYPE_EVENT, false );
	SetParamInfo( P_SONG_NEXT, "Next song", FF_TYPE_EVENT, false );
	SetParamInfo( P_SONG_PREV, "Previous song", FF_TYPE_EVENT, false );
	SetOptionParamInfo( P_MOTION, "Placement", 3, 0 );
	for( int k = 0; k < 3; ++k ) SetParamElementInfo( P_MOTION, k, kMotions[ k ], (float)k );
	SetOptionParamInfo( P_PULSE_SOURCE, "Pulse from", 3, 0 );
	for( int k = 0; k < 3; ++k ) SetParamElementInfo( P_PULSE_SOURCE, k, kPulseSources[ k ], (float)k );

	ConnectLink();
}

LyricSource::~LyricSource() = default;

void LyricSource::ConnectLink()
{
	int port = std::atoi( pPort.c_str() );
	if( port <= 0 || port > 65535 ) port = 7400;
	if( link && linkPort == port ) { link->SetBridge( pBridge ); return; }
	link     = lyric::LyricLink::Acquire( port );
	linkPort = port;
	link->SetBridge( pBridge );
	builtKey.clear();
}

void LyricSource::Command( const char* address )
{
	if( link ) link->Send( pBridge, address, { lyric::OscArg{ 'f', 0, 1.f, "" } } );
}

FFResult LyricSource::InitGL( const FFGLViewportStruct* vp )
{
	if( !shader.Compile( kVertex, kFragment ) || !quad.Initialise() )
	{
		DeInitGL();
		return FF_FAIL;
	}
	glGenTextures( 1, &texture );
	ScopedTextureBinding tb( GL_TEXTURE_2D, texture );
	glTexParameteri( GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR );
	glTexParameteri( GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR );
	glTexParameteri( GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE );
	glTexParameteri( GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE );
	texW = texH = 0;
	builtKey.clear();
	return CFFGLPlugin::InitGL( vp );
}

FFResult LyricSource::DeInitGL()
{
	shader.FreeGLResources();
	quad.Release();
	if( texture ) glDeleteTextures( 1, &texture );
	texture = 0;
	return FF_SUCCESS;
}

void LyricSource::Rebuild( const lyric::LyricState& st, int W, int H )
{
	int fontIdx          = std::max( 0, std::min( kFontCount - 1, (int)std::lround( pFont ) ) );
	std::string fontName = fontIdx == 0 ? st.font : kFonts[ fontIdx ];
	int caseIdx          = (int)std::lround( pCase );
	std::string tcase    = caseIdx > 0 && caseIdx < 4 ? kCaseIds[ caseIdx ] : st.style.textCase;
	auto font            = lyric::FontLibrary::Get().Find( fontName );
	std::vector< std::string > texts;
	for( auto& w : st.words ) texts.push_back( tcase == "upper" ? lyric::ToUpperAscii( w ) : tcase == "lower" ? lyric::ToLowerAscii( w ) : w );
	double margin = std::min( 0.4f, std::max( 0.f, st.style.margin ) );
	double scale  = st.style.size * ( pSize * 2.0 );
	auto layout   = lyric::LayoutCard( texts, st.layout, lyric::Measurer( *font ), W * ( 1 - 2 * margin ), H * ( 1 - 2 * margin ), scale );
	raster.Build( *font, texts, layout, W, H );
	lastAlpha.clear();
}

FFResult LyricSource::ProcessOpenGL( ProcessOpenGLStruct* pGL )
{
	int W = (int)currentViewport.width, H = (int)currentViewport.height;
	if( W <= 0 || H <= 0 || !link ) return FF_FAIL;
	lyric::LyricState st = link->Snapshot();
	double now           = lyric::NowSeconds();

	bool hint = !st.everReceived && pStatus > 0.5f;
	if( hint )
	{
		// "Waiting for lyrics" note so it's obvious the plugin is loaded but nothing is arriving yet.
		if( hintBuiltFor != W * 100000.0 + H || builtKey != "hint" )
		{
			std::string msg = link->Listening() ? "Lyric Visualizer: waiting for the bridge on UDP " + std::to_string( link->Port() )
			                                    : "Lyric Visualizer: UDP port " + std::to_string( link->Port() ) + " is busy - change Listen port";
			auto font = lyric::FontLibrary::Get().Find( "Inter" );
			std::vector< std::string > words;
			for( size_t a = 0, b; a < msg.size(); a = b + 1 )
			{
				b = msg.find( ' ', a );
				if( b == std::string::npos ) b = msg.size();
				if( b > a ) words.push_back( msg.substr( a, b - a ) );
			}
			auto layout = lyric::LayoutCard( words, "line", lyric::Measurer( *font ), W * 0.8, H * 0.08, 1.0, 1 );
			raster.Build( *font, words, layout, W, H );
			std::vector< float > al( words.size(), 0.6f );
			std::vector< std::array< float, 3 > > rgb( words.size(), { 1, 1, 1 } );
			raster.Compose( al, rgb, pixels );
			builtKey     = "hint";
			hintBuiltFor = W * 100000.0 + H;
			lastAlpha.clear();
			showingCard = true;
			goto upload;
		}
		goto draw;
	}
	if( !st.hasCard )
	{
		if( showingCard ) { pixels.assign( (size_t)W * H * 4, 0 ); showingCard = false; builtKey.clear(); goto upload; }
		goto draw;
	}
	{
		std::string key = std::to_string( st.cardVersion ) + "|" + std::to_string( W ) + "x" + std::to_string( H ) + "|" +
		                  std::to_string( pFont ) + "|" + std::to_string( pSize ) + "|" + std::to_string( pCase );
		if( key != builtKey ) { Rebuild( st, W, H ); builtKey = key; }

		int revIdx         = (int)std::lround( pReveal );
		std::string reveal = revIdx > 0 && revIdx < 4 ? kRevealIds[ revIdx ] : st.style.reveal;
		std::array< float, 3 > col{ 1, 1, 1 }, acc{ 1, 0.82f, 0.25f };
		if( pAppColors > 0.5f ) { ParseHex( st.style.color, col ); ParseHex( st.style.accent, acc ); }
		else { col = { pRed, pGreen, pBlue }; acc = col; }
		std::vector< float > alpha( st.words.size(), 1.f );
		std::vector< std::array< float, 3 > > rgb( st.words.size(), col );
		for( size_t k = 0; k < st.words.size(); ++k )
		{
			if( k < st.emph.size() && st.emph[ k ] ) rgb[ k ] = acc;
			if( st.layout == "word" || reveal == "all" ) continue;
			if( (int)k <= st.word )
				alpha[ k ] = reveal == "build" ? std::min( 1.f, (float)( ( now - st.wordTimes[ k ] ) / 0.08 ) ) : 1.f;
			else
				alpha[ k ] = reveal == "karaoke" ? 0.3f : 0.f;
			alpha[ k ] = std::round( alpha[ k ] * 32 ) / 32;// fewer re-uploads during fades
		}
		showingCard = true;
		if( alpha != lastAlpha || rgb != lastRgb )
		{
			raster.Compose( alpha, rgb, pixels );
			lastAlpha = alpha;
			lastRgb   = rgb;
			goto upload;
		}
		goto draw;
	}

upload:
	{
		ScopedTextureBinding tb( GL_TEXTURE_2D, texture );
		glPixelStorei( GL_UNPACK_ALIGNMENT, 1 );
		if( texW != W || texH != H )
		{
			glTexImage2D( GL_TEXTURE_2D, 0, GL_RGBA8, W, H, 0, GL_RGBA, GL_UNSIGNED_BYTE, pixels.size() == (size_t)W * H * 4 ? pixels.data() : nullptr );
			texW = W;
			texH = H;
		}
		else if( pixels.size() == (size_t)W * H * 4 )
			glTexSubImage2D( GL_TEXTURE_2D, 0, 0, 0, W, H, GL_RGBA, GL_UNSIGNED_BYTE, pixels.data() );
	}

draw:
	{
		float a = 1, scale = 1, dy = 0, tx = 0, ty = 0, rot = 0;
		if( st.hasCard && !hint )
		{
			int animIdx      = (int)std::lround( pAnim );
			std::string anim = animIdx > 0 && animIdx < 6 ? kAnimIds[ animIdx ] : st.style.anim;
			float age        = (float)( now - st.cardTime );
			if( anim == "pop" ) { a = std::min( 1.f, age / 0.08f ); scale = 1 + 0.12f * std::pow( std::max( 0.f, 1 - age / 0.18f ), 2.f ); }
			else if( anim == "fade" ) a = std::min( 1.f, age / 0.25f );
			else if( anim == "slide" ) { a = std::min( 1.f, age / 0.15f ); dy = 0.06f * ( 1 - 2 * st.style.margin ) * ( 1 - Ease( age / 0.25f ) ); }
			else if( anim == "zoom" ) { a = std::min( 1.f, age / 0.15f ); scale = 0.85f + 0.15f * Ease( age / 0.3f ); }
			smoothLevel += ( st.level - smoothLevel ) * 0.35f;
			scale *= 1 + st.style.pulse * ( pPulse * 2 ) * PulseLevel( smoothLevel, (int)std::lround( pPulseSource ), barPhase ) * 0.1f;
			int motIdx         = (int)std::lround( pMotion );
			std::string motion = motIdx > 0 && motIdx < 3 ? kMotionIds[ motIdx ] : st.style.motion;
			auto mo            = lyric::MotionFor( st.cardId, st.layout, motion );
			float margin       = std::min( 0.4f, std::max( 0.f, st.style.margin ) );
			scale *= (float)mo.scale;
			tx  = (float)( mo.dx * W * ( 1 - 2 * margin ) );
			ty  = (float)( mo.dy * H * ( 1 - 2 * margin ) ) + dy * H;// slide: starts lower and rises
			rot = (float)mo.rot;
		}
		if( texW == 0 ) return FF_SUCCESS;
		ScopedShaderBinding sb( shader.GetGLID() );
		ScopedSamplerActivation sa( 0 );
		ScopedTextureBinding tb( GL_TEXTURE_2D, texture );
		glUniform1i( shader.FindUniform( "Text" ), 0 );
		glUniform1f( shader.FindUniform( "Scale" ), scale );
		glUniform2f( shader.FindUniform( "Translate" ), tx, ty );
		glUniform1f( shader.FindUniform( "Rot" ), rot );
		glUniform2f( shader.FindUniform( "Size" ), (float)W, (float)H );
		glUniform1f( shader.FindUniform( "Alpha" ), a );
		quad.Draw();
	}
	return FF_SUCCESS;
}

FFResult LyricSource::SetFloatParameter( unsigned int index, float value )
{
	switch( index )
	{
	case P_FONT: pFont = value; break;
	case P_SIZE: pSize = value; break;
	case P_CASE: pCase = value; break;
	case P_ANIM: pAnim = value; break;
	case P_REVEAL: pReveal = value; break;
	case P_PULSE: pPulse = value; break;
	case P_APP_COLORS: pAppColors = value; lastRgb.clear(); break;
	case P_RED: pRed = value; lastRgb.clear(); break;
	case P_GREEN: pGreen = value; lastRgb.clear(); break;
	case P_BLUE: pBlue = value; lastRgb.clear(); break;
	case P_STATUS: pStatus = value; builtKey.clear(); break;
	case P_NEXT: if( value > 0.5f ) Command( "/lyric/next" ); break;
	case P_BACK: if( value > 0.5f ) Command( "/lyric/prev" ); break;
	case P_TAP: if( value > 0.5f ) Command( "/lyric/tap" ); break;
	case P_PLAY: if( value > 0.5f ) Command( "/lyric/toggle" ); break;
	case P_HIDE: if( value > 0.5f ) Command( "/lyric/hide" ); break;
	case P_SONG_NEXT: if( value > 0.5f ) Command( "/lyric/song/next" ); break;
	case P_SONG_PREV: if( value > 0.5f ) Command( "/lyric/song/prev" ); break;
	case P_MOTION: pMotion = value; break;
	case P_PULSE_SOURCE: pPulseSource = value; break;
	default: return FF_FAIL;
	}
	return FF_SUCCESS;
}

FFResult LyricSource::SetTextParameter( unsigned int index, const char* value )
{
	std::string v = value ? value : "";
	if( index == P_PORT ) { pPort = v; ConnectLink(); return FF_SUCCESS; }
	if( index == P_BRIDGE ) { pBridge = v.empty() ? "127.0.0.1:7401" : v; ConnectLink(); return FF_SUCCESS; }
	return FF_FAIL;
}

float LyricSource::GetFloatParameter( unsigned int index )
{
	switch( index )
	{
	case P_FONT: return pFont;
	case P_SIZE: return pSize;
	case P_CASE: return pCase;
	case P_ANIM: return pAnim;
	case P_REVEAL: return pReveal;
	case P_PULSE: return pPulse;
	case P_APP_COLORS: return pAppColors;
	case P_RED: return pRed;
	case P_GREEN: return pGreen;
	case P_BLUE: return pBlue;
	case P_STATUS: return pStatus;
	case P_MOTION: return pMotion;
	case P_PULSE_SOURCE: return pPulseSource;
	default: return 0.f;
	}
}

char* LyricSource::GetTextParameter( unsigned int index )
{
	if( index == P_PORT ) return const_cast< char* >( pPort.c_str() );
	if( index == P_BRIDGE ) return const_cast< char* >( pBridge.c_str() );
	return CFFGLPlugin::GetTextParameter( index );
}
