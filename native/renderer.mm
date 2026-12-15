// One isolated AppKit process owns one VST3 editor. No DAW window, playback or IO device.
#import <Cocoa/Cocoa.h>
#import <QuartzCore/QuartzCore.h>
#import <ScreenCaptureKit/ScreenCaptureKit.h>
#include "host.hpp"
#include <cmath>

using namespace vstview;
static NSString *dest;
static NSMutableDictionary *report;
[[noreturn]] static void finish(NSString *error) {
    if (error)
        report[@"error"] = error;
    NSData *d = [NSJSONSerialization dataWithJSONObject:report options:0 error:nil];
    [d writeToFile:[dest stringByAppendingString:@".json"] atomically:YES];
    _Exit(error ? 1 : 0);
}
static bool sane(ViewRect r) {
    int64 w = (int64)r.right - r.left, h = (int64)r.bottom - r.top;
    return w >= 8 && h >= 8 && w <= 6000 && h <= 6000 && w * h <= 12000000;
}
struct Frame final : Ref<IPlugFrame, IPlugFrame_iid> {
    NSWindow *window;
    tresult resizeView(IPlugView *v, ViewRect *rect) override {
        if (!v || !rect || !sane(*rect) || ![NSThread isMainThread])
            return kInvalidArgument;
        [window setContentSize:NSMakeSize(rect->getWidth(), rect->getHeight())];
        return v->onSize(rect);
    }
};
static NSString *hexID(const TUID id) {
    NSMutableString *key = [NSMutableString string];
    for (int j = 0; j < 16; ++j)
        [key appendFormat:@"%02X", (unsigned char)id[j]];
    return key;
}
static NSData *dataFor(NSDictionary *cfg, NSString *key) {
    NSString *s = cfg[key];
    if (!s.length)
        return nil;
    NSData *d = [[NSData alloc] initWithBase64EncodedString:s options:0];
    if (!d)
        finish(@"Invalid base64 plug-in state");
    return d;
}
static void check(tresult code, NSString *task) {
    if (code != kResultOk)
        finish([NSString stringWithFormat:@"%@ failed (%d)", task, (int)code]);
}
struct Editor {
    CFBundleRef bundle;
    IPluginFactory *factory = nullptr;
    Host *host = new Host;
    Handler *handler = new Handler;
    IComponent *component = nullptr;
    IEditController *controller = nullptr;
    IConnectionPoint *c1 = nullptr, *c2 = nullptr;
    Frame *frame = new Frame;
    IPlugView *view = nullptr;
    NSData *processorState, *uiState;
    bool separate = false, connected = false;
    void load(NSDictionary *cfg) {
        NSURL *file = [NSURL fileURLWithPath:cfg[@"path"] isDirectory:YES];
        bundle = CFBundleCreate(nullptr, (__bridge CFURLRef)file);
        if (!bundle || !CFBundleLoadExecutable(bundle))
            finish(@"Unable to load VST3 binary. Check platform, architecture and installation.");
        auto enter =
            (bool (*)(CFBundleRef))CFBundleGetFunctionPointerForName(bundle, CFSTR("bundleEntry"));
        auto get = (IPluginFactory * (*)())
            CFBundleGetFunctionPointerForName(bundle, CFSTR("GetPluginFactory"));
        if (!get || (enter && !enter(bundle)) || !(factory = get()))
            finish(@"VST3 factory unavailable");
        IPluginFactory3 *f3 = nullptr;
        if (factory->queryInterface(IPluginFactory3_iid, (void **)&f3) == kResultOk && f3) {
            f3->setHostContext(host);
            f3->release();
        }
        NSString *wanted = [cfg[@"classId"] uppercaseString];
        PClassInfo cls;
        bool found = false;
        for (int i = 0; i < factory->countClasses(); i++) {
            if (factory->getClassInfo(i, &cls) != kResultOk ||
                strcmp(cls.category, kVstAudioEffectClass))
                continue;
            if (wanted.length && ![hexID(cls.cid) isEqualToString:wanted])
                continue;
            found = true;
            break;
        }
        if (!found)
            finish(@"No matching VST3 processor class in this bundle");
        report[@"classId"] = hexID(cls.cid);
        report[@"className"] = [NSString stringWithUTF8String:cls.name] ?: @"VST3";
        check(factory->createInstance(cls.cid, IComponent_iid, (void **)&component),
              @"Create component");
        check(component->initialize(host), @"Initialize component");
        if (component->queryInterface(IEditController_iid, (void **)&controller) != kResultOk ||
            !controller) {
            TUID cc{};
            check(component->getControllerClassId(cc), @"Get controller ID");
            check(factory->createInstance(cc, IEditController_iid, (void **)&controller),
                  @"Create controller");
            check(controller->initialize(host), @"Initialize controller");
            separate = true;
        }
        controller->setComponentHandler(handler);
        if (separate) {
            component->queryInterface(IConnectionPoint_iid, (void **)&c1);
            controller->queryInterface(IConnectionPoint_iid, (void **)&c2);
            if (c1 && c2) {
                c1->connect(c2);
                c2->connect(c1);
                connected = true;
            }
        }
        processorState = dataFor(cfg, @"component");
        uiState = dataFor(cfg, @"controller");
        if (processorState) {
            auto stream = new Stream(processorState.bytes, processorState.length);
            check(component->setState(stream), @"Restore processor state");
            stream->seek(0, IBStream::kIBSeekSet, nullptr);
            tresult status = controller->setComponentState(stream);
            if (separate)
                check(status, @"Restore controller from processor");
            stream->release();
        }
        if (uiState) {
            auto stream = new Stream(uiState.bytes, uiState.length);
            check(controller->setState(stream), @"Restore editor state");
            stream->release();
        }
        if (wanted.length && !processorState && !uiState)
            finish(@"Requested project state is empty");
        unsigned applied = 0;
        for (NSDictionary *entry in cfg[@"params"]) {
            auto id = [entry[@"id"] unsignedIntValue];
            double val = [entry[@"value"] doubleValue];
            if (val < 0 || val > 1 || !std::isfinite(val))
                finish(@"Invalid normalized parameter");
            if (controller->setParamNormalized(id, val) == kResultOk &&
                std::abs(controller->getParamNormalized(id) - val) < 1e-5)
                ++applied;
            else
                finish([NSString stringWithFormat:@"Could not recall automated parameter %u", id]);
        }
        report[@"overrides"] = @(applied);
        report[@"stateRestored"] = @(processorState != nil || uiState != nil);
        view = controller->createView(ViewType::kEditor);
        if (!view || view->isPlatformTypeSupported(kPlatformTypeNSView) != kResultOk)
            finish(@"This plug-in does not expose a native macOS VST3 editor");
        ViewRect r;
        if (view->getSize(&r) != kResultOk || !sane(r))
            finish(@"Invalid editor dimensions");
        NSWindow *w = [[NSWindow alloc] initWithContentRect:NSMakeRect(0, 0, r.getWidth(), r.getHeight())
                                                  styleMask:NSWindowStyleMaskBorderless
                                                    backing:NSBackingStoreBuffered
                                                      defer:NO];
        frame->window = w;
        w.releasedWhenClosed = NO;
        w.hasShadow = NO;
        w.ignoresMouseEvents = YES;
        w.level = NSNormalWindowLevel - 1;
        w.collectionBehavior =
            NSWindowCollectionBehaviorIgnoresCycle | NSWindowCollectionBehaviorTransient;
        [w center];
        view->setFrame(frame);
        check(view->attached((__bridge void *)w.contentView, kPlatformTypeNSView),
              @"Attach native editor");
        [w orderBack:nil];
        [w displayIfNeeded];
        [CATransaction flush];
    }
    void close() {
        [frame->window orderOut:nil];
        view->removed();
        view->setFrame(nullptr);
        view->release();
        controller->setComponentHandler(nullptr);
        if (connected) {
            c1->disconnect(c2);
            c2->disconnect(c1);
        }
        if (c1)
            c1->release();
        if (c2)
            c2->release();
        if (separate)
            controller->terminate();
        controller->release();
        component->terminate();
        component->release();
        factory->release();
        auto leave = (bool (*)())CFBundleGetFunctionPointerForName(bundle, CFSTR("bundleExit"));
        if (leave)
            leave();
        frame->release();
        handler->release();
        host->release();
    }
};
// Check luminance spread to avoid returning white/black placeholders.
static BOOL hasContent(CGImageRef img) {
    if (!img)
        return NO;
    uint8_t pix[96 * 64];
    CGColorSpaceRef cs = CGColorSpaceCreateDeviceGray();
    auto ctx = CGBitmapContextCreate(pix, 96, 64, 8, 96, cs, kCGImageAlphaNone);
    CGColorSpaceRelease(cs);
    if (!ctx)
        return NO;
    memset(pix, 0, sizeof(pix));
    CGContextDrawImage(ctx, CGRectMake(0, 0, 96, 64), img);
    CGContextRelease(ctx);
    auto extremes = std::minmax_element(std::begin(pix), std::end(pix));
    return *extremes.second - *extremes.first > 10;
}
static void take(Editor *ed, int retries) {
    NSWindow *win = ed->frame->window;
    [win displayIfNeeded];
    [CATransaction flush];
    CGWindowID wid = (CGWindowID)win.windowNumber;
    [SCShareableContent getCurrentProcessShareableContentWithCompletionHandler:^(
                            SCShareableContent *content, NSError *err) {
      SCWindow *own = nil;
      for (SCWindow *w in content.windows)
          if (w.windowID == wid) {
              own = w;
              break;
          }
      if (!own)
          finish(err.localizedDescription
                     ?: @"Own editor window not available in current desktop session");
      auto filter = [[SCContentFilter alloc] initWithDesktopIndependentWindow:own];
      SCStreamConfiguration *c = [SCStreamConfiguration new];
      c.width = std::round(own.frame.size.width * filter.pointPixelScale);
      c.height = std::round(own.frame.size.height * filter.pointPixelScale);
      if (c.width < 8 || c.height < 8 || c.width * c.height > 50000000)
          finish(@"Invalid Retina capture dimensions");
      c.showsCursor = NO;
      c.ignoreShadowsSingleWindow = YES;
      [SCScreenshotManager
          captureImageWithFilter:filter
                   configuration:c
               completionHandler:^(CGImageRef img, NSError *e) {
                 if (!hasContent(img)) {
                     if (retries > 0) {
                         dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 250 * NSEC_PER_MSEC),
                                        dispatch_get_main_queue(), ^{
                                          take(ed, retries - 1);
                                        });
                         return;
                     }
                     finish(e.localizedDescription
                                ?: @"Editor rendered an empty window. Increase wait_ms or check native "
                                   @"GUI support.");
                 }
                 NSBitmapImageRep *rep = [[NSBitmapImageRep alloc] initWithCGImage:img];
                 NSData *png = [rep representationUsingType:NSBitmapImageFileTypePNG properties:@{}];
                 if (![png writeToFile:dest atomically:YES])
                     finish(@"Failed to encode PNG");
                 report[@"width"] = @(CGImageGetWidth(img));
                 report[@"height"] = @(CGImageGetHeight(img));
                 dispatch_async(dispatch_get_main_queue(), ^{
                   ed->close();
                   finish(nil);
                 });
               }];
    }];
}
int main(int argc, const char **argv) {
    @autoreleasepool {
        if (argc != 2)
            return 2;
        dest = [NSString stringWithUTF8String:argv[1]];
        report = [NSMutableDictionary dictionary];
        NSData *d = [[NSFileHandle fileHandleWithStandardInput] readDataToEndOfFile];
        NSDictionary *cfg = [NSJSONSerialization JSONObjectWithData:d options:0 error:nil];
        if (![cfg isKindOfClass:[NSDictionary class]] || !cfg[@"path"])
            finish(@"Invalid input");
        [NSApplication sharedApplication];
        [NSApp setActivationPolicy:NSApplicationActivationPolicyAccessory];
        [NSApp finishLaunching];
        auto editor = new Editor;
        editor->load(cfg);
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, [cfg[@"wait_ms"] intValue] * NSEC_PER_MSEC),
                       dispatch_get_main_queue(), ^{
                         take(editor, 3);
                       });
        [NSApp run];
        return 1;
    }
}
