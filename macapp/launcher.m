// Solomon.app's own program. macOS gives the microphone, Accessibility, Screen
// Recording and Automation permissions to the app that started a process, so this
// small program starts Solomon's Python and stays running: the permissions then
// belong to "Solomon", not to a Python shared with every other project.
#import <Cocoa/Cocoa.h>

@interface Launcher : NSObject <NSApplicationDelegate>
@property(strong) NSTask *solomon;
@property(copy) NSString *root;
@end

@implementation Launcher

// The Python of the copy of Solomon this app was built for.
- (NSString *)python {
  return [self.root stringByAppendingPathComponent:@".venv/bin/python"];
}

- (NSTask *)run:(NSArray<NSString *> *)arguments {
  NSTask *task = [NSTask new];
  task.executableURL = [NSURL fileURLWithPath:[self python]];
  task.arguments = [@[ @"-m", @"solomon.solomon_desktop" ] arrayByAddingObjectsFromArray:arguments];
  task.currentDirectoryURL = [NSURL fileURLWithPath:self.root];
  NSMutableDictionary *env = [NSProcessInfo.processInfo.environment mutableCopy];
  env[@"SOLOMON_APP"] = NSBundle.mainBundle.bundlePath;
  task.environment = env;
  NSError *error = nil;
  return [task launchAndReturnError:&error] ? task : nil;
}

- (void)applicationDidFinishLaunching:(NSNotification *)note {
  self.root = [NSBundle.mainBundle objectForInfoDictionaryKey:@"SolomonRoot"];
  if (![NSFileManager.defaultManager isExecutableFileAtPath:[self python]]) {
    NSAlert *alert = [NSAlert new];
    alert.messageText = @"Solomon's files weren't found";
    alert.informativeText = [NSString
        stringWithFormat:@"This app runs Solomon from %@, and it isn't there. Build the app "
                         @"again from Solomon's folder with: make app",
                         self.root];
    [NSApp activateIgnoringOtherApps:YES];
    [alert runModal];
    exit(1);
  }
  // Started at login it stays in the menu bar; opened by hand it shows its window.
  BOOL atLogin = [NSProcessInfo.processInfo.arguments containsObject:@"--at-login"];
  self.solomon = [self run:atLogin ? @[] : @[ @"--open" ]];
  if (!self.solomon) exit(1);
  __weak Launcher *me = self;
  self.solomon.terminationHandler = ^(NSTask *task) {
    // Quit from Solomon's menu, or it gave up after repeated crashes.
    if (task == me.solomon) exit(task.terminationStatus);
  };
  // `kill` and launchd stop this program with a signal: take Solomon along.
  for (NSNumber *sig in @[ @(SIGTERM), @(SIGINT), @(SIGHUP) ]) {
    signal(sig.intValue, SIG_IGN);
    static NSMutableArray *sources;
    if (!sources) sources = [NSMutableArray new];
    dispatch_source_t source = dispatch_source_create(DISPATCH_SOURCE_TYPE_SIGNAL, sig.intValue, 0,
                                                      dispatch_get_main_queue());
    dispatch_source_set_event_handler(source, ^{
      [NSApp terminate:nil];
    });
    dispatch_resume(source);
    [sources addObject:source];
  }
}

// Opened again while running (a second double-click): show the window.
- (BOOL)applicationShouldHandleReopen:(NSApplication *)app hasVisibleWindows:(BOOL)visible {
  [self run:@[ @"--open" ]];
  return NO;
}

// Logout, or a signal: stop Solomon and wait until its server is down too.
- (void)applicationWillTerminate:(NSNotification *)note {
  NSTask *task = self.solomon;
  self.solomon = nil;
  if (task.running) {
    [task terminate];
    [task waitUntilExit];
  }
}

@end

int main(void) {
  @autoreleasepool {
    NSApplication *app = NSApplication.sharedApplication;
    Launcher *launcher = [Launcher new];
    app.delegate = launcher;
    [app run];
  }
  return 0;
}
