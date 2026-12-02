#pragma once
#include <FFGLSDK.h>

#include <memory>
#include <string>
#include <vector>

#include "LyricLink.h"
#include "TextRaster.h"

class LyricSource : public CFFGLPlugin
{
public:
	LyricSource();
	~LyricSource() override;

	FFResult InitGL( const FFGLViewportStruct* vp ) override;
	FFResult ProcessOpenGL( ProcessOpenGLStruct* pGL ) override;
	FFResult DeInitGL() override;

	FFResult SetFloatParameter( unsigned int index, float value ) override;
	FFResult SetTextParameter( unsigned int index, const char* value ) override;
	float GetFloatParameter( unsigned int index ) override;
	char* GetTextParameter( unsigned int index ) override;

private:
	void ConnectLink();
	void Command( const char* address );
	void Rebuild( const lyric::LyricState& st, int W, int H );

	// parameters
	float pFont = 0, pSize = 0.5f, pCase = 0, pAnim = 0, pReveal = 0, pPulse = 0.5f;
	float pAppColors = 1, pRed = 1, pGreen = 1, pBlue = 1, pStatus = 1, pMotion = 0, pPulseSource = 0;
	std::string pPort = "7400", pBridge = "127.0.0.1:7401";

	std::shared_ptr< lyric::LyricLink > link;
	int linkPort = 0;

	// render state
	ffglex::FFGLShader shader;
	ffglex::FFGLScreenQuad quad;
	GLuint texture = 0;
	int texW = 0, texH = 0;
	std::string builtKey;
	lyric::CardRaster raster;
	std::vector< float > lastAlpha;
	std::vector< std::array< float, 3 > > lastRgb;
	std::vector< uint8_t > pixels;
	bool showingCard = false;
	float smoothLevel = 0;
	double hintBuiltFor = -1;
};
