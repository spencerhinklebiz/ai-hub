#pragma once
// Kinetic placement. Exact port of web/js/motion.js (checked against shared/motion_cases.json).
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <string>

namespace lyric
{
inline double Rand01( uint32_t seed )
{
	uint32_t x = seed * 2654435761u;
	x ^= x >> 13;
	x *= 1274126177u;
	x ^= x >> 16;
	return x / 4294967296.0;
}

struct CardMotion
{
	double scale = 1, dx = 0, dy = 0, rot = 0;// dx, dy: fractions of the text box; rot: radians, clockwise on screen
};

inline CardMotion MotionFor( const std::string& cardId, const std::string& layout, const std::string& motion )
{
	CardMotion m;
	if( motion != "kinetic" ) return m;
	double v   = std::atof( cardId.c_str() );
	uint32_t n = (uint32_t)(uint64_t)std::fabs( std::trunc( v ) );
	double r1  = Rand01( n * 3u + 1u ) * 2 - 1;
	double r2  = Rand01( n * 3u + 2u ) * 2 - 1;
	double r3  = Rand01( n * 3u + 3u ) * 2 - 1;
	bool word  = layout == "word";
	m.scale    = word ? 0.8 : 0.92;
	double room = ( 1 - m.scale ) / 2;
	m.dx  = r1 * room * 0.9;
	m.dy  = r2 * room * 0.9;
	m.rot = r3 * ( word ? 6 : 2.5 ) * 3.14159265358979323846 / 180;
	return m;
}
}// namespace lyric
