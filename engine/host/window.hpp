#pragma once

#include <functional>
#include <string>

bool open_window(bool fullscreen);
void enable_menu_preview();  // SDK menu tests without a window, no changes to settings files
int run_window(const std::function<int()> &emulate);
// reads SDL's events, the keyboard and the game controllers into the console's two controller ports (once a frame in a window
// run). Without a window pad_test supplies its own SDL_NUM_SCANCODES keyboard snapshot.
void poll_input(const unsigned char *keyboard = nullptr);
// the player's keys.ini at this path and the controllers.ini next to it (open_window and host/pad_test.cpp)
void read_input_settings(const std::string &keys_path);

// SDL virtual gamepad callbacks in the input script and controller tests.
int virtual_rumble_success();
