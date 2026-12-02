// Port of web/js/layout.js. Keep identical: shared/layout_cases.json is checked against all three.
#pragma once
#include <algorithm>
#include <cmath>
#include <functional>
#include <string>
#include <vector>

namespace lyric
{
static const float kBaselineShift = 0.35f;
static const float kLineHeight    = 1.08f;
static const float kTextHeight    = 1.0f;

struct LaidWord
{
	int i;
	float x, w;
};
struct LaidLine
{
	float y, w;
	std::vector< LaidWord > words;
};
struct Layout
{
	float size = 0;
	std::vector< LaidLine > lines;
};

inline void compositions( int n, int parts, std::vector< int >& cur, const std::function< void( const std::vector< int >& ) >& f )
{
	if( parts == 1 )
	{
		cur.push_back( n );
		f( cur );
		cur.pop_back();
		return;
	}
	for( int first = 1; first <= n - parts + 1; ++first )
	{
		cur.push_back( first );
		compositions( n - first, parts - 1, cur, f );
		cur.pop_back();
	}
}

// measure(text) = advance width at font size 1
inline Layout LayoutCard( const std::vector< std::string >& texts, const std::string& layout,
                          const std::function< double( const std::string& ) >& measure,
                          double boxW, double boxH, double scale = 1.0, int maxLines = 4 )
{
	Layout out;
	int n = (int)texts.size();
	if( n == 0 )
		return out;
	int maxL = layout == "word" ? std::min( 2, n ) : std::min( maxLines, n );
	std::vector< double > widths;
	for( auto& t : texts )
		widths.push_back( measure( t ) );
	double space = measure( " " );

	struct Best
	{
		bool set = false;
		double size = 0, maxW = 0;
		int L = 0;
		std::vector< int > comp;
	} best;
	std::vector< int > cur;
	for( int L = 1; L <= std::max( 1, maxL ); ++L )
	{
		compositions( n, L, cur, [&]( const std::vector< int >& comp ) {
			int i       = 0;
			double maxW = 0;
			for( int len : comp )
			{
				double w = 0;
				for( int k = 0; k < len; ++k, ++i )
				{
					if( k )
						w += space;
					w += widths[ i ];
				}
				maxW = std::max( maxW, w );
			}
			double h    = ( L - 1 ) * (double)kLineHeight + kTextHeight;
			double size = std::min( boxW / std::max( maxW, 1e-6 ), boxH / h );
			bool better = !best.set ||
			              ( L > best.L ? size > best.size * 1.04 : size > best.size + 1e-9 ) ||
			              ( L == best.L && std::fabs( size - best.size ) <= 1e-9 && maxW < best.maxW - 1e-9 );
			if( better )
			{
				best.set  = true;
				best.size = size;
				best.maxW = maxW;
				best.L    = L;
				best.comp = comp;
			}
		} );
	}
	double size = best.size * scale;
	out.size    = (float)size;
	int i       = 0;
	for( int k = 0; k < (int)best.comp.size(); ++k )
	{
		int len   = best.comp[ k ];
		double gw = 0;
		for( int m = 0; m < len; ++m )
			gw += ( m ? space : 0 ) + widths[ i + m ];
		LaidLine line;
		line.w   = (float)( gw * size );
		line.y   = (float)( ( k - ( best.L - 1 ) / 2.0 ) * kLineHeight * size );
		double x = -gw * size / 2;
		for( int m = 0; m < len; ++m, ++i )
		{
			if( m )
				x += space * size;
			line.words.push_back( { i, (float)x, (float)( widths[ i ] * size ) } );
			x += widths[ i ] * size;
		}
		out.lines.push_back( line );
	}
	return out;
}

}// namespace lyric
