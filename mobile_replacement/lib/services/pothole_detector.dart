import 'dart:io';
import 'dart:typed_data';

import 'package:image/image.dart' as img;
import 'package:tflite_flutter/tflite_flutter.dart';

class PotholeDetection {
  const PotholeDetection(
    this.confidence, {
    this.threshold = PotholeDetector.defaultConfidenceThreshold,
  });

  final double confidence;
  final double threshold;

  bool get accepted => confidence >= _float32(threshold);

  static double _float32(double value) {
    final rounded = Float32List(1);
    rounded[0] = value;
    return rounded[0];
  }
}

class PotholeDetector {
  PotholeDetector({this.confidenceThreshold = 0.7});

  static const double defaultConfidenceThreshold = 0.7;
  static const int _width = 640;
  static const int _height = 640;
  static const int _candidateCount = 8400;
  static const int _channelCount = 5;
  final double confidenceThreshold;
  Interpreter? _interpreter;
  IsolateInterpreter? _isolate;

  Future<void> initialize() async {
    final interpreter = await Interpreter.fromAsset(
      'assets/models/best.tflite',
      options: InterpreterOptions()..threads = 2,
    );
    final input = interpreter.getInputTensor(0);
    final output = interpreter.getOutputTensor(0);
    if (input.shape.join(',') != '1,3,$_height,$_width' ||
        output.shape.join(',') != '1,$_channelCount,$_candidateCount' ||
        input.type.value != TfLiteType.kTfLiteFloat32 ||
        output.type.value != TfLiteType.kTfLiteFloat32) {
      interpreter.close();
      throw StateError(
        'The embedded model tensor layout does not match the inspected '
        'CivicPulse model.',
      );
    }

    _interpreter = interpreter;
    _isolate = await IsolateInterpreter.create(address: interpreter.address);
  }

  Future<PotholeDetection> detect(File photo) async {
    final isolate = _isolate;
    if (isolate == null) {
      throw StateError('The pothole model is not ready.');
    }

    final source = img.decodeImage(await photo.readAsBytes());
    if (source == null) {
      throw const FormatException('The camera photo could not be decoded.');
    }

    final resized = img.copyResize(
      source,
      width: _width,
      height: _height,
      maintainAspect: true,
      backgroundColor: img.ColorRgb8(114, 114, 114),
      interpolation: img.Interpolation.linear,
    );
    final input = _makeInput(resized);
    final outputBytes = Uint8List(_channelCount * _candidateCount * 4);
    await isolate.run(input, outputBytes);
    final output = Float32List.view(outputBytes.buffer);
    return PotholeDetection(
      bestPotholeConfidence(output, _candidateCount),
      threshold: confidenceThreshold,
    );
  }

  static double bestPotholeConfidence(Float32List output, int candidateCount) {
    if (output.length != _channelCount * candidateCount) {
      throw const FormatException('Unexpected pothole model output size.');
    }

    var best = 0.0;
    final scoreOffset = 4 * candidateCount;
    for (var candidate = 0; candidate < candidateCount; candidate++) {
      final score = output[scoreOffset + candidate];
      if (score.isFinite && score >= 0 && score <= 1 && score > best) {
        best = score;
      }
    }
    return best;
  }

  Uint8List _makeInput(img.Image image) {
    final values = Uint8List(_width * _height * 3 * 4);
    final bytes = ByteData.sublistView(values);

    for (var y = 0; y < _height; y++) {
      for (var x = 0; x < _width; x++) {
        final pixel = image.getPixel(x, y);
        final pixelIndex = y * _width + x;
        bytes.setFloat32(
          pixelIndex * 4,
          pixel.rNormalized.toDouble(),
          Endian.little,
        );
        bytes.setFloat32(
          (_height * _width + pixelIndex) * 4,
          pixel.gNormalized.toDouble(),
          Endian.little,
        );
        bytes.setFloat32(
          (2 * _height * _width + pixelIndex) * 4,
          pixel.bNormalized.toDouble(),
          Endian.little,
        );
      }
    }
    return values;
  }

  Future<void> close() async {
    await _isolate?.close();
    _interpreter?.close();
    _isolate = null;
    _interpreter = null;
  }
}
