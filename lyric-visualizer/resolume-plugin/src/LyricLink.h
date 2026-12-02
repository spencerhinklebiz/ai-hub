// Receives lyrics from the bridge over OSC/UDP and sends button presses back. No OpenGL: unit-testable.
#pragma once
#include <atomic>
#include <cstdint>
#include <map>
#include <memory>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

namespace lyric
{
struct OscArg
{
	char type = 0;// 'i', 'f', 's'
	int32_t i = 0;
	float f   = 0;
	std::string s;
	float Num() const { return type == 'i' ? (float)i : type == 'f' ? f : 0.f; }
};
struct OscMessage
{
	std::string address;
	std::vector< OscArg > args;
};

// Parse a datagram (message or bundle). Returns false if it isn't OSC.
bool ParseOsc( const uint8_t* data, size_t size, std::vector< OscMessage >& out );
std::vector< uint8_t > BuildOsc( const std::string& address, const std::vector< OscArg >& args );

struct Style
{
	std::string textCase = "upper", reveal = "build", anim = "pop", color = "#ffffff", accent = "#ffd23f", motion = "center";
	float size = 0.9f, pulse = 0.5f, glow = 0.f, margin = 0.07f;
};

struct LyricState
{
	uint64_t version = 0;   // bumps on every change
	uint64_t cardVersion = 0;
	bool everReceived = false;
	bool hasCard = false;
	std::string cardId, font = "Anton", layout = "phrase";
	std::vector< std::string > words;
	std::vector< bool > emph;
	int word = -1;
	double cardTime = 0;            // seconds (steady clock) when the card arrived
	std::vector< double > wordTimes;// when each word was sung
	Style style;
	float level = 0;
};

double NowSeconds();

// Apply one message to the state. Returns true if it was ours.
bool ApplyMessage( LyricState& st, const OscMessage& m, double now );

// One UDP listener per port, shared by every plugin instance in the process.
class LyricLink
{
public:
	static std::shared_ptr< LyricLink > Acquire( int port );
	~LyricLink();
	LyricState Snapshot();
	uint64_t Version() const { return version.load(); }
	int Port() const { return port; }
	bool Listening() const { return listening; }
	// Send a command to the bridge (host:port), e.g. "/lyric/next"
	void Send( const std::string& hostPort, const std::string& address, const std::vector< OscArg >& args = {} );
	void SetBridge( const std::string& hostPort );

private:
	explicit LyricLink( int port );
	void Run();
	int port;
	std::atomic< bool > running{ true };
	std::atomic< uint64_t > version{ 0 };
	bool listening = false;
	std::thread thread;
	std::mutex mutex;
	LyricState state;
	std::string bridge = "127.0.0.1:7401";
	intptr_t sock = -1;
};

}// namespace lyric
