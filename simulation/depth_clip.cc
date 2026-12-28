// Gives Gazebo's Ogre 1 depth camera a near clip of 0.1 m. phase1_up.sh builds this and loads it into the simulation.
//
// gz-rendering 8 (OgreDepthCamera.cc, UpdateRenderTarget) ignores the near clip of the SDF and draws with 0.0001 m.
// That leaves the depth buffer too little precision to sort surfaces up to about 15% apart, so the ground was drawn over
// the lower part of everything that stands on it. The next thing it calls is Viewport::setBackgroundColour, which is
// replaced here: it corrects the camera first. No other camera uses a near clip this small.
#include <OgreCamera.h>
#include <OgreViewport.h>
#include <dlfcn.h>

void Ogre::Viewport::setBackgroundColour(const ColourValue &colour)
{
  using Original = void (*)(Viewport *, const ColourValue &);
  static const auto original = reinterpret_cast<Original>(
      dlsym(RTLD_NEXT, "_ZN4Ogre8Viewport19setBackgroundColourERKNS_11ColourValueE"));
  if (mCamera && mCamera->getNearClipDistance() < 0.001f)
    mCamera->setNearClipDistance(0.1f);
  original(this, colour);
}
