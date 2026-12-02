#include "LyricLink.h"

#include <algorithm>
#include <chrono>
#include <cstring>
#include <sstream>

#if defined( _WIN32 )
#	define WIN32_LEAN_AND_MEAN
#	include <winsock2.h>
#	include <ws2tcpip.h>
#	pragma comment( lib, "ws2_32.lib" )
using socklen_t = int;
#	define CLOSESOCK closesocket
#else
#	include <arpa/inet.h>
#	include <netdb.h>
#	include <netinet/in.h>
#	include <sys/socket.h>
#	include <sys/time.h>
#	include <unistd.h>
#	define CLOSESOCK close
#endif

namespace lyric
{
double NowSeconds()
{
	using namespace std::chrono;
	return duration< double >( steady_clock::now().time_since_epoch() ).count();
}

// ------------------------------------------------------------------ OSC

static size_t Pad4( size_t n ) { return ( n + 3 ) & ~size_t( 3 ); }

static bool ReadString( const uint8_t* d, size_t size, size_t& pos, std::string& out )
{
	size_t start = pos;
	while( pos < size && d[ pos ] ) ++pos;
	if( pos >= size ) return false;
	out.assign( (const char*)d + start, pos - start );
	pos = start + Pad4( pos - start + 1 );
	return pos <= size;
}

static uint32_t Be32( const uint8_t* p ) { return ( uint32_t( p[ 0 ] ) << 24 ) | ( uint32_t( p[ 1 ] ) << 16 ) | ( uint32_t( p[ 2 ] ) << 8 ) | p[ 3 ]; }

bool ParseOsc( const uint8_t* d, size_t size, std::vector< OscMessage >& out )
{
	if( size < 4 ) return false;
	if( size >= 16 && std::memcmp( d, "#bundle", 8 ) == 0 )
	{
		size_t pos = 16;
		while( pos + 4 <= size )
		{
			uint32_t n = Be32( d + pos );
			pos += 4;
			if( n > size - pos ) return false;
			if( !ParseOsc( d + pos, n, out ) ) return false;
			pos += n;
		}
		return true;
	}
	if( d[ 0 ] != '/' ) return false;
	OscMessage m;
	size_t pos = 0;
	if( !ReadString( d, size, pos, m.address ) ) return false;
	std::string tags;
	if( pos < size && !ReadString( d, size, pos, tags ) ) return false;
	for( size_t k = 1; k < tags.size(); ++k )
	{
		OscArg a;
		a.type = tags[ k ];
		switch( a.type )
		{
		case 'i':
			if( pos + 4 > size ) return false;
			a.i = (int32_t)Be32( d + pos );
			pos += 4;
			break;
		case 'f':
		{
			if( pos + 4 > size ) return false;
			uint32_t u = Be32( d + pos );
			std::memcpy( &a.f, &u, 4 );
			pos += 4;
			break;
		}
		case 's':
		case 'S':
			a.type = 's';
			if( !ReadString( d, size, pos, a.s ) ) return false;
			break;
		case 'd':
		case 'h':
		case 't':
		{
			if( pos + 8 > size ) return false;
			uint64_t u = ( uint64_t( Be32( d + pos ) ) << 32 ) | Be32( d + pos + 4 );
			if( a.type == 'd' ) { double v; std::memcpy( &v, &u, 8 ); a.type = 'f'; a.f = (float)v; }
			else { a.type = 'i'; a.i = (int32_t)u; }
			pos += 8;
			break;
		}
		case 'T': a.type = 'i'; a.i = 1; break;
		case 'F': a.type = 'i'; a.i = 0; break;
		case 'b':
		{
			if( pos + 4 > size ) return false;
			uint32_t n = Be32( d + pos );
			pos += 4 + Pad4( n );
			if( pos > size ) return false;
			continue;
		}
		default: continue;// N, I, unknown: no payload
		}
		m.args.push_back( a );
	}
	out.push_back( m );
	return true;
}

static void PutString( std::vector< uint8_t >& b, const std::string& s )
{
	b.insert( b.end(), s.begin(), s.end() );
	size_t n = Pad4( s.size() + 1 ) - s.size();
	b.insert( b.end(), n, 0 );
}
static void Put32( std::vector< uint8_t >& b, uint32_t v )
{
	for( int k = 3; k >= 0; --k ) b.push_back( uint8_t( v >> ( k * 8 ) ) );
}

std::vector< uint8_t > BuildOsc( const std::string& address, const std::vector< OscArg >& args )
{
	std::vector< uint8_t > b;
	PutString( b, address );
	std::string tags = ",";
	for( auto& a : args ) tags += a.type;
	PutString( b, tags );
	for( auto& a : args )
	{
		if( a.type == 'i' ) Put32( b, (uint32_t)a.i );
		else if( a.type == 'f' ) { uint32_t u; std::memcpy( &u, &a.f, 4 ); Put32( b, u ); }
		else if( a.type == 's' ) PutString( b, a.s );
	}
	return b;
}

// ------------------------------------------------------------------ state

static std::vector< std::string > SplitWords( const std::string& s )
{
	std::vector< std::string > out;
	std::istringstream in( s );
	std::string w;
	while( in >> w ) out.push_back( w );
	return out;
}

bool ApplyMessage( LyricState& st, const OscMessage& m, double now )
{
	const auto& a = m.args;
	auto str      = [&]( size_t k ) { return k < a.size() && a[ k ].type == 's' ? a[ k ].s : std::string(); };
	auto num      = [&]( size_t k, float def ) { return k < a.size() && a[ k ].type != 's' ? a[ k ].Num() : def; };
	if( m.address == "/lyric/card" )
	{
		auto words = SplitWords( str( 1 ) );
		if( words.empty() ) return true;
		std::string e = str( 4 );
		std::vector< bool > emph( words.size(), false );
		for( size_t k = 0; k < words.size() && k < e.size(); ++k ) emph[ k ] = e[ k ] == '1';
		std::string font   = str( 2 ).empty() ? "Anton" : str( 2 );
		std::string layout = str( 3 ).empty() ? "phrase" : str( 3 );
		// The bridge repeats the current card when we say hello: don't restart its entrance.
		if( st.hasCard && str( 0 ) == st.cardId && words == st.words )
		{
			if( font != st.font || layout != st.layout || emph != st.emph )
			{
				st.font = font; st.layout = layout; st.emph = emph;
				++st.cardVersion;
			}
			st.everReceived = true;
			++st.version;
			return true;
		}
		st.words   = words;
		st.cardId  = str( 0 );
		st.font    = font;
		st.layout  = layout;
		st.emph    = emph;
		st.hasCard  = true;
		st.word     = -1;
		st.cardTime = now;
		st.wordTimes.assign( st.words.size(), now );
		++st.cardVersion;
	}
	else if( m.address == "/lyric/word" )
	{
		int i = (int)num( 0, -1 );
		for( int k = std::max( 0, st.word + 1 ); k <= i && k < (int)st.wordTimes.size(); ++k ) st.wordTimes[ k ] = now;
		st.word = i;
	}
	else if( m.address == "/lyric/clear" )
	{
		st.hasCard = false;
		++st.cardVersion;
	}
	else if( m.address == "/lyric/level" )
	{
		st.level = num( 0, 0 );
		return true;// no version bump: level changes many times a second
	}
	else if( m.address == "/lyric/style" )
	{
		Style s = st.style;
		if( !str( 0 ).empty() ) s.textCase = str( 0 );
		if( !str( 1 ).empty() ) s.reveal = str( 1 );
		if( !str( 2 ).empty() ) s.anim = str( 2 );
		if( !str( 3 ).empty() ) s.color = str( 3 );
		if( !str( 4 ).empty() ) s.accent = str( 4 );
		s.size   = num( 5, s.size );
		s.pulse  = num( 6, s.pulse );
		s.glow   = num( 7, s.glow );
		s.margin = num( 8, s.margin );
		if( !str( 9 ).empty() ) s.motion = str( 9 );// added in 0.2; older bridges send 9 args
		Style& o = st.style;
		bool relayout = s.textCase != o.textCase || s.size != o.size || s.margin != o.margin;
		st.style      = s;
		if( relayout ) ++st.cardVersion;
	}
	else
		return false;
	st.everReceived = true;
	++st.version;
	return true;
}

// ------------------------------------------------------------------ socket

static std::mutex gRegistryMutex;
static std::map< int, std::weak_ptr< LyricLink > > gRegistry;

std::shared_ptr< LyricLink > LyricLink::Acquire( int port )
{
	std::lock_guard< std::mutex > lock( gRegistryMutex );
	auto it = gRegistry.find( port );
	if( it != gRegistry.end() )
		if( auto p = it->second.lock() ) return p;
	std::shared_ptr< LyricLink > p( new LyricLink( port ) );
	gRegistry[ port ] = p;
	return p;
}

LyricLink::LyricLink( int p ) : port( p )
{
#if defined( _WIN32 )
	WSADATA wsa;
	WSAStartup( MAKEWORD( 2, 2 ), &wsa );
#endif
	auto s = socket( AF_INET, SOCK_DGRAM, 0 );
	sock   = (intptr_t)s;
	int yes = 1;
	setsockopt( s, SOL_SOCKET, SO_REUSEADDR, (const char*)&yes, sizeof( yes ) );
	sockaddr_in addr{};
	addr.sin_family      = AF_INET;
	addr.sin_port        = htons( (uint16_t)port );
	addr.sin_addr.s_addr = htonl( INADDR_ANY );
	listening            = bind( s, (sockaddr*)&addr, sizeof( addr ) ) == 0;
#if defined( _WIN32 )
	DWORD tv = 100;
	setsockopt( s, SOL_SOCKET, SO_RCVTIMEO, (const char*)&tv, sizeof( tv ) );
#else
	timeval tv{ 0, 100000 };
	setsockopt( s, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof( tv ) );
#endif
	thread = std::thread( [ this ] { Run(); } );
}

LyricLink::~LyricLink()
{
	running = false;
	if( thread.joinable() ) thread.join();
	CLOSESOCK( (decltype( socket( 0, 0, 0 ) ))sock );
}

void LyricLink::SetBridge( const std::string& hp )
{
	std::lock_guard< std::mutex > lock( mutex );
	bridge = hp;
}

void LyricLink::Run()
{
	std::vector< uint8_t > buf( 65536 );
	double lastHello = 0;
	auto s           = (decltype( socket( 0, 0, 0 ) ))sock;
	while( running )
	{
		double now = NowSeconds();
		if( now - lastHello > 5.0 )
		{
			// tells the bridge where we are (and asks for the current card)
			std::string b;
			{
				std::lock_guard< std::mutex > lock( mutex );
				b = bridge;
			}
			Send( b, "/lyric/hello", { OscArg{ 'i', port, 0, "" } } );
			lastHello = now;
		}
		if( !listening ) { std::this_thread::sleep_for( std::chrono::milliseconds( 100 ) ); continue; }
		auto n = recvfrom( s, (char*)buf.data(), (int)buf.size(), 0, nullptr, nullptr );
		if( n <= 0 ) continue;
		std::vector< OscMessage > msgs;
		if( !ParseOsc( buf.data(), (size_t)n, msgs ) ) continue;
		std::lock_guard< std::mutex > lock( mutex );
		double t = NowSeconds();
		for( auto& m : msgs ) ApplyMessage( state, m, t );
		version = state.version;
	}
}

LyricState LyricLink::Snapshot()
{
	std::lock_guard< std::mutex > lock( mutex );
	return state;
}

void LyricLink::Send( const std::string& hostPort, const std::string& address, const std::vector< OscArg >& args )
{
	auto colon       = hostPort.rfind( ':' );
	std::string host = colon == std::string::npos ? hostPort : hostPort.substr( 0, colon );
	int p            = colon == std::string::npos ? 7401 : std::atoi( hostPort.c_str() + colon + 1 );
	if( host.empty() ) host = "127.0.0.1";
	addrinfo hints{}, *res = nullptr;
	hints.ai_family   = AF_INET;
	hints.ai_socktype = SOCK_DGRAM;
	if( getaddrinfo( host.c_str(), std::to_string( p ).c_str(), &hints, &res ) != 0 || !res ) return;
	auto data = BuildOsc( address, args );
	auto s    = (decltype( socket( 0, 0, 0 ) ))sock;
	sendto( s, (const char*)data.data(), (int)data.size(), 0, res->ai_addr, (socklen_t)res->ai_addrlen );
	freeaddrinfo( res );
}

}// namespace lyric
