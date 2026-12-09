import 'package:flutter/material.dart';

/// J.A.R.V.I.S. design tokens, ChatGPT dark (pinned by Sir on 2026-12-09).
/// One system for the whole app: quiet grey surfaces, white pill for the main action,
/// colour only where it carries meaning (running, waiting for Sir, done, error).
abstract final class J {
  // ---------------------------------------------------------------- color
  static const void_ = Color(0xFF212121); // main ground
  static const abyss = Color(0xFF171717); // drawer, sheets behind
  static const panel = Color(0xFF262626); // raised surfaces, lists
  static const raised = Color(0xFF2F2F2F); // hover, selected row
  static const field = Color(0xFF303030); // composer, inputs, Sir's bubble
  static const line = Color(0xFF313131);
  static const lineBright = Color(0xFF424242);
  static const ice = Color(0xFFF4F4F4); // primary action fill (white pill)
  static const cyan = Color(0xFFECECEC); // former accent: now plain light ink for active states and links
  static const cyanDeep = Color(0xFFA8A8A8);
  static const blue = Color(0xFF6EA8FE); // something runs right now
  static const amber = Color(0xFFF2B440); // waits for Sir
  static const red = Color(0xFFF26B5E); // error, kill switch
  static const green = Color(0xFF5BC98C); // done
  static const text = Color(0xFFECECEC);
  static const text2 = Color(0xFFB4B4B4);
  static const text3 = Color(0xFF969696);

  // ---------------------------------------------------------------- space / shape
  static const s1 = 4.0, s2 = 8.0, s3 = 12.0, s4 = 16.0, s5 = 24.0, s6 = 32.0, s7 = 48.0;
  static const radius = 14.0;
  static const radiusLg = 20.0;
  static const radiusPill = 28.0;
  static const hit = 48.0; // minimum touch target

  // ---------------------------------------------------------------- motion
  static const quick = Duration(milliseconds: 140);
  static const base = Duration(milliseconds: 240);
  static const slow = Duration(milliseconds: 420);
  static const cinematic = Duration(milliseconds: 900);
  static const enter = Curves.easeOutCubic;
  static const exit = Curves.easeInCubic;
  static const settle = Curves.easeOutBack;
  static const expo = Cubic(0.16, 1, 0.3, 1);

  // ---------------------------------------------------------------- type
  // System sans (Roboto on Android) like ChatGPT's app; two weights: 400 and 600.
  static TextStyle _sans(double size, FontWeight weight, {Color color = text, double spacing = 0, double height = 1.4}) =>
      TextStyle(fontSize: size, fontWeight: weight, color: color, letterSpacing: spacing, height: height);

  /// Small data and meta text (times, counts, versions): the text face with tabular figures, no mono costume.
  static TextStyle mono(double size, {Color color = text2, double weight = 420, double spacing = 0}) => TextStyle(
        fontSize: size < 12.5 ? 12.5 : size,
        fontWeight: weight >= 550 ? FontWeight.w600 : FontWeight.w400,
        color: color,
        letterSpacing: 0,
        height: 1.35,
        fontFeatures: const [FontFeature.tabularFigures()],
      );

  /// Code, paths and branch names.
  static TextStyle code(double size, {Color color = text2}) =>
      TextStyle(fontFamily: 'JetBrainsMono', fontSize: size, color: color, height: 1.45);

  static final wordmark = _sans(17, FontWeight.w600, height: 1.1);
  static final display = _sans(28, FontWeight.w600, spacing: -0.3, height: 1.15);
  static final title = _sans(19, FontWeight.w600, spacing: -0.1, height: 1.25);
  static final body = _sans(16, FontWeight.w400, height: 1.5);
  static final bodyDim = _sans(15, FontWeight.w400, color: text2, height: 1.45);
  static final label = _sans(14, FontWeight.w400, color: text2);
  static final caps = _sans(13.5, FontWeight.w600, color: text3, height: 1.3);

  static ThemeData theme() {
    final base = ThemeData(brightness: Brightness.dark, useMaterial3: true);
    return base.copyWith(
      scaffoldBackgroundColor: void_,
      colorScheme: const ColorScheme.dark(
        surface: void_,
        primary: ice,
        onPrimary: void_,
        secondary: text2,
        error: red,
        onSurface: text,
        surfaceContainerHighest: field,
      ),
      textTheme: base.textTheme.apply(bodyColor: text, displayColor: text),
      splashFactory: InkSparkle.splashFactory,
      highlightColor: Colors.transparent,
      dividerColor: line,
      drawerTheme: const DrawerThemeData(backgroundColor: abyss, scrimColor: Color(0x99000000), width: 304),
      snackBarTheme: SnackBarThemeData(
        backgroundColor: panel,
        contentTextStyle: _sans(15, FontWeight.w400),
        behavior: SnackBarBehavior.floating,
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16)),
      ),
      switchTheme: SwitchThemeData(
        thumbColor: WidgetStateProperty.resolveWith((s) => s.contains(WidgetState.selected) ? Colors.white : text2),
        trackColor: WidgetStateProperty.resolveWith((s) => s.contains(WidgetState.selected) ? blue : lineBright),
        trackOutlineColor: const WidgetStatePropertyAll(Colors.transparent),
      ),
      textSelectionTheme: const TextSelectionThemeData(
        cursorColor: text,
        selectionColor: Color(0x596EA8FE),
        selectionHandleColor: blue,
      ),
      pageTransitionsTheme: const PageTransitionsTheme(builders: {
        TargetPlatform.android: PredictiveBackPageTransitionsBuilder(),
      }),
    );
  }
}
