import 'dart:io';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:image/image.dart' as img;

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
    required this.citizenToken,
  });

  final String reportId;
  final double latitude;
  final double longitude;
  final double gpsAccuracy;
  final String status;
  final String citizenToken;

  factory ReportReceipt.fromJson(Map<String, dynamic> json) {
    return ReportReceipt(
      reportId: json['report_id'] as String,
      latitude: (json['latitude'] as num).toDouble(),
      longitude: (json['longitude'] as num).toDouble(),
      gpsAccuracy: (json['gps_accuracy'] as num).toDouble(),
      status: json['status'] as String,
      citizenToken: json['citizen_token'] as String,
    );
  }
}

class WorkerSession {
  const WorkerSession({required this.workerId, required this.email, required this.name, required this.accessToken});
  final String workerId;
  final String email;
  final String name;
  final String accessToken;
}

class WorkerTicket {
  const WorkerTicket({required this.reportId, required this.latitude, required this.longitude, required this.status, required this.imageUrl});
  final String reportId;
  final double latitude;
  final double longitude;
  final String status;
  final String imageUrl;

  factory WorkerTicket.fromJson(Map<String, dynamic> json) {
    return WorkerTicket(
      reportId: json['report_id'] as String,
      latitude: (json['latitude'] as num).toDouble(),
      longitude: (json['longitude'] as num).toDouble(),
      status: json['status'] as String,
      imageUrl: json['image_url'] as String,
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
    required String receiptToken,
    required void Function(double progress) onProgress,
  }) async {
    if (mobileApiToken.isEmpty) {
      throw const CivicPulseApiException(
        'This app build is missing its mobile API credential. Install the latest configured CivicPulse app build.',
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
      final decodedImage = img.decodeImage(await photo.readAsBytes());
      if (decodedImage == null) {
        throw const CivicPulseApiException(
          'The captured photo could not be prepared for upload. Retake it and try again.',
        );
      }
      final orientedImage = img.bakeOrientation(decodedImage);
      final maxDimension = orientedImage.width > orientedImage.height
          ? orientedImage.width
          : orientedImage.height;
      final uploadImage = maxDimension > 2048
          ? img.copyResize(
              orientedImage,
              width: orientedImage.width >= orientedImage.height ? 2048 : null,
              height: orientedImage.height > orientedImage.width ? 2048 : null,
            )
          : orientedImage;
      final uploadBytes = Uint8List.fromList(
        img.encodeJpg(uploadImage, quality: 85),
      );
      final response = await _dio.post<Map<String, dynamic>>(
        '/api/mobile/reports',
        data: FormData.fromMap({
          'image': MultipartFile.fromBytes(
            uploadBytes,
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
          'receipt_token': receiptToken,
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

  Future<WorkerSession> workerLogin({required String email, required String password}) async {
    try {
      final response = await _dio.post<Map<String, dynamic>>(
        '/api/worker/auth/login',
        data: {'email': email, 'password': password},
      );
      final data = response.data;
      if (data == null) throw const CivicPulseApiException('The server returned an empty login response.');
      return WorkerSession(
        workerId: data['worker_id'] as String,
        email: data['email'] as String,
        name: data['name'] as String,
        accessToken: data['access_token'] as String,
      );
    } on DioException catch (error) {
      final serverDetail = error.response?.data;
      if (serverDetail is Map && serverDetail['detail'] is String) {
        throw CivicPulseApiException(serverDetail['detail'] as String);
      }
      throw CivicPulseApiException(error.message ?? 'Worker login failed. Please retry.');
    }
  }

  Future<List<WorkerTicket>> getWorkerTickets(String accessToken) async {
    try {
      final response = await _dio.get<List<dynamic>>(
        '/api/worker/reports',
        options: Options(headers: {'Authorization': 'Bearer $accessToken'}),
      );
      return (response.data ?? const [])
          .map((item) => WorkerTicket.fromJson(item as Map<String, dynamic>))
          .toList();
    } on DioException catch (error) {
      final serverDetail = error.response?.data;
      if (serverDetail is Map && serverDetail['detail'] is String) {
        throw CivicPulseApiException(serverDetail['detail'] as String);
      }
      throw CivicPulseApiException(error.message ?? 'Could not load assigned tickets.');
    }
  }

  Future<void> resolveTicket({
    required String accessToken,
    required String reportId,
    required File photo,
    required double latitude,
    required double longitude,
    required double gpsAccuracy,
    required DateTime capturedAt,
  }) async {
    try {
      await _dio.post<Map<String, dynamic>>(
        '/api/worker/reports/$reportId/resolve',
        data: FormData.fromMap({
          'image': await MultipartFile.fromFile(
            photo.path,
            filename: 'resolution_$reportId.jpg',
            contentType: DioMediaType('image', 'jpeg'),
          ),
          'latitude': latitude.toString(),
          'longitude': longitude.toString(),
          'gps_accuracy': gpsAccuracy.toString(),
          'captured_at': capturedAt.toUtc().toIso8601String(),
        }),
        options: Options(headers: {'Authorization': 'Bearer $accessToken'}),
      );
    } on DioException catch (error) {
      final serverDetail = error.response?.data;
      if (serverDetail is Map && serverDetail['detail'] is String) {
        throw CivicPulseApiException(serverDetail['detail'] as String);
      }
      throw CivicPulseApiException(error.message ?? 'Completion upload failed. Please retry.');
    }
  }
}

class CivicPulseApiException implements Exception {
  const CivicPulseApiException(this.message);

  final String message;

  @override
  String toString() => message;
}
