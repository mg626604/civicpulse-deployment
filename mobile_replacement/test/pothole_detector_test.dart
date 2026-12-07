import 'dart:typed_data';

import 'package:civicpulse_mobile/services/pothole_detector.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  group('pothole model output', () {
    test('accepts a pothole score at the 70% boundary', () {
      final output = Float32List(5 * 3);
      output[4 * 3] = 0.31;
      output[4 * 3 + 1] = 0.7;
      output[4 * 3 + 2] = 0.44;

      final detection = PotholeDetection(
        PotholeDetector.bestPotholeConfidence(output, 3),
      );

      expect(detection.confidence, closeTo(0.7, 0.000001));
      expect(detection.accepted, isTrue);
    });

    test('rejects a score below 70%', () {
      final output = Float32List(5 * 2);
      output[4 * 2] = 0.69;
      output[4 * 2 + 1] = 0.2;

      final detection = PotholeDetection(
        PotholeDetector.bestPotholeConfidence(output, 2),
      );

      expect(detection.accepted, isFalse);
    });

    test('ignores non-finite and out-of-range scores', () {
      final output = Float32List(5 * 4);
      output[4 * 4] = double.nan;
      output[4 * 4 + 1] = 1.2;
      output[4 * 4 + 2] = -0.1;
      output[4 * 4 + 3] = 0.68;

      expect(
        PotholeDetector.bestPotholeConfidence(output, 4),
        closeTo(0.68, 0.000001),
      );
    });

    test('rejects an output buffer with the wrong size', () {
      expect(
        () => PotholeDetector.bestPotholeConfidence(Float32List(4), 1),
        throwsFormatException,
      );
    });
  });
}
