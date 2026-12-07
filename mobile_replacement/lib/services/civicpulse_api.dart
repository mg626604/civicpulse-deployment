import 'dart:io';

import 'package:dio/dio.dart';

const String apiBaseUrl = String.fromEnvironment(
  'CIVICPULSE_API_BASE_URL',
  defaultValue: 'http://10.0.2.2:8000',
);
const String mobileApiToken = String.fromEnvironment('CIVICPULSE_MOBILE_TOKEN');

class ReportReceipt {
  const ReportReceipt({
    required this.reportId,
    required this.latitude,
    required this.longitude,
    required this.gpsAccuracy,
    required this.status,
  });

  final String reportId;
  final double latitude;
  final double longitude;
  final double gpsAccuracy;
  final String status;

  factory ReportReceipt.fromJson(Map<String, dynamic> json) {
    return ReportReceipt(
      reportId: json['report_id'] as String,
      latitude: (json['latitude'] as num).toDouble(),
      longitude: (json['longitude'] as num).toDouble(),
      gpsAccuracy: (json['gps_accuracy'] as num).toDouble(),
      status: json['status'] as String,
    );
  }
}

class CivicPulseApi {
  CivicPulseApi()
    : _dio = Dio(
        BaseOptions(
          baseUrl: apiBaseUrl,
          connectTimeout: const Duration(seconds: 15),
          sendTimeout: const Duration(seconds: 90),
          receiveTimeout: const Duration(seconds: 30),
        ),
      );

  final Dio _dio;

  Future<ReportReceipt> uploadReport({
    required File photo,
    required double latitude,
    required double longitude,
    required double gpsAccuracy,
    required DateTime capturedAt,
    required double detectionConfidence,
    required String deviceReportId,
    required void Function(double progress) onProgress,
  }) async {
    if (mobileApiToken.isEmpty) {
      throw const CivicPulseApiException(
        'The mobile API token is not configured for this build.',
      );
    }
    final uri = Uri.tryParse(apiBaseUrl);
    if (uri == null ||
        (uri.scheme != 'http' && uri.scheme != 'https') ||
        uri.host.isEmpty) {
      throw const CivicPulseApiException(
        'The CivicPulse API URL is invalid. Configure CIVICPULSE_API_BASE_URL.',
      );
    }

    try {
      final response = await _dio.post<Map<String, dynamic>>(
        '/api/mobile/reports',
        data: FormData.fromMap({
          'image': await MultipartFile.fromFile(
            photo.path,
            filename: 'pothole_$deviceReportId.jpg',
            contentType: DioMediaType('image', 'jpeg'),
          ),
          'latitude': latitude.toString(),
          'longitude': longitude.toString(),
          'gps_accuracy': gpsAccuracy.toString(),
          'captured_at': capturedAt.toUtc().toIso8601String(),
          'detection_confidence': detectionConfidence.toStringAsFixed(6),
          'detection_model': 'CivicPulseLocal-best.tflite',
          'device_report_id': deviceReportId,
        }),
        options: Options(headers: {'Authorization': 'Bearer $mobileApiToken'}),
        onSendProgress: (sent, total) {
          if (total > 0) onProgress(sent / total);
        },
      );
      final data = response.data;
      if (data == null) {
        throw const CivicPulseApiException(
          'The server returned an empty upload response.',
        );
      }
      return ReportReceipt.fromJson(data);
    } on DioException catch (error) {
      final serverDetail = error.response?.data;
      if (serverDetail is Map && serverDetail['detail'] is String) {
        throw CivicPulseApiException(serverDetail['detail'] as String);
      }
      if (error.type == DioExceptionType.connectionTimeout ||
          error.type == DioExceptionType.connectionError ||
          error.type == DioExceptionType.sendTimeout) {
        throw const CivicPulseApiException(
          'Could not reach CivicPulse. Check the phone network and API address, then retry.',
        );
      }
      throw CivicPulseApiException(
        error.message ?? 'Report upload failed. Please retry.',
      );
    } on FormatException catch (error) {
      throw CivicPulseApiException(error.message);
    } on TypeError {
      throw const CivicPulseApiException(
        'The server response did not match the report API contract.',
      );
    }
  }
}

class CivicPulseApiException implements Exception {
  const CivicPulseApiException(this.message);

  final String message;

  @override
  String toString() => message;
}
