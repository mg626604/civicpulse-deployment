import 'dart:async';
import 'dart:io';
import 'dart:math';

import 'package:camera/camera.dart';
import 'package:flutter/material.dart';
import 'package:geolocator/geolocator.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:uuid/uuid.dart';

import 'services/civicpulse_api.dart';
import 'services/pothole_detector.dart';

const Color _navy = Color(0xFF173347);
const Color _teal = Color(0xFF188B7F);
const double _minimumGpsAccuracyMetres = 50;

String _newCitizenToken() {
  final random = Random.secure();
  return List.generate(
    32,
    (_) => random.nextInt(256).toRadixString(16).padLeft(2, '0'),
  ).join();
}

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  runApp(const CivicPulseMobileApp());
}

class CivicPulseMobileApp extends StatelessWidget {
  const CivicPulseMobileApp({super.key});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'CivicPulse',
      debugShowCheckedModeBanner: false,
      theme: ThemeData(
        colorScheme: ColorScheme.fromSeed(
          seedColor: _teal,
          surface: const Color(0xFFF5F8F7),
        ),
        scaffoldBackgroundColor: const Color(0xFFF5F8F7),
        useMaterial3: true,
        appBarTheme: const AppBarTheme(
          backgroundColor: Colors.white,
          foregroundColor: _navy,
          centerTitle: false,
          elevation: 0,
        ),
      ),
      home: const RoleShell(),
    );
  }
}

class RoleShell extends StatefulWidget {
  const RoleShell({super.key});

  @override
  State<RoleShell> createState() => _RoleShellState();
}

class _RoleShellState extends State<RoleShell> {
  int _index = 0;

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: IndexedStack(index: _index, children: const [ReportCaptureScreen(), WorkerScreen()]),
      bottomNavigationBar: NavigationBar(
        selectedIndex: _index,
        onDestinationSelected: (index) => setState(() => _index = index),
        destinations: const [
          NavigationDestination(icon: Icon(Icons.add_a_photo_outlined), label: 'Citizen report'),
          NavigationDestination(icon: Icon(Icons.engineering_outlined), label: 'Field worker'),
        ],
      ),
    );
  }
}

class WorkerScreen extends StatefulWidget {
  const WorkerScreen({super.key});

  @override
  State<WorkerScreen> createState() => _WorkerScreenState();
}

class _WorkerScreenState extends State<WorkerScreen> {
  final CivicPulseApi _api = CivicPulseApi();
  final TextEditingController _email = TextEditingController();
  final TextEditingController _password = TextEditingController();
  WorkerSession? _session;
  List<WorkerTicket> _tickets = [];
  WorkerTicket? _selected;
  CameraController? _camera;
  bool _loading = false;
  bool _capturing = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    unawaited(_restoreSession());
  }

  Future<void> _restoreSession() async {
    final preferences = await SharedPreferences.getInstance();
    final accessToken = preferences.getString('worker_access_token');
    final workerId = preferences.getString('worker_id');
    final email = preferences.getString('worker_email');
    final name = preferences.getString('worker_name');
    if (!mounted || accessToken == null || workerId == null || email == null || name == null) return;
    setState(() {
      _session = WorkerSession(workerId: workerId, email: email, name: name, accessToken: accessToken);
    });
    await _refreshTickets();
  }

  Future<void> _saveSession(WorkerSession session) async {
    final preferences = await SharedPreferences.getInstance();
    await preferences.setString('worker_access_token', session.accessToken);
    await preferences.setString('worker_id', session.workerId);
    await preferences.setString('worker_email', session.email);
    await preferences.setString('worker_name', session.name);
  }

  Future<void> _logout() async {
    final preferences = await SharedPreferences.getInstance();
    await preferences.remove('worker_access_token');
    await preferences.remove('worker_id');
    await preferences.remove('worker_email');
    await preferences.remove('worker_name');
    if (!mounted) return;
    setState(() {
      _session = null;
      _tickets = [];
      _selected = null;
      _error = null;
    });
  }

  Future<void> _initializeCamera() async {
    try {
      final cameras = await availableCameras();
      if (cameras.isEmpty) throw Exception('No camera is available');
      final back = cameras.where((camera) => camera.lensDirection == CameraLensDirection.back);
      final controller = CameraController(back.isNotEmpty ? back.first : cameras.first, ResolutionPreset.high, enableAudio: false);
      await controller.initialize();
      if (!mounted) {
        await controller.dispose();
        return;
      }
      setState(() => _camera = controller);
    } catch (error) {
      if (mounted) {
        setState(() {
          _error = 'Camera is not ready. Enable camera permission in Android settings, then open the ticket again.';
        });
      }
    }
  }

  Future<void> _login() async {
    setState(() { _loading = true; _error = null; });
    try {
      final session = await _api.workerLogin(email: _email.text.trim(), password: _password.text);
      if (!mounted) return;
      await _saveSession(session);
      setState(() => _session = session);
      await _refreshTickets();
    } catch (error) {
      if (mounted) setState(() => _error = error.toString());
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _refreshTickets() async {
    final session = _session;
    if (session == null) return;
    setState(() { _loading = true; _error = null; });
    try {
      final tickets = await _api.getWorkerTickets(session.accessToken);
      if (mounted) setState(() => _tickets = tickets);
    } catch (error) {
      if (mounted) {
        final message = error.toString().toLowerCase();
        if (message.contains('expired') || message.contains('authentication') || message.contains('session') || message.contains('unavailable')) {
          await _logout();
        } else {
          setState(() => _error = error.toString());
        }
      }
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _ensureCamera() async {
    if (_camera?.value.isInitialized == true) return;
    setState(() { _error = null; });
    await _initializeCamera();
  }

  Future<void> _completeSelected() async {
    final session = _session;
    final selected = _selected;
    final camera = _camera;
    if (session == null || selected == null || camera == null || !camera.value.isInitialized || _capturing) return;
    setState(() { _capturing = true; _error = null; });
    try {
      if (!await Geolocator.isLocationServiceEnabled()) throw const _LocationIssue('Turn on location services.');
      var permission = await Geolocator.checkPermission();
      if (permission == LocationPermission.denied) permission = await Geolocator.requestPermission();
      if (permission == LocationPermission.denied || permission == LocationPermission.deniedForever) {
        throw const _LocationIssue('Allow location permission to verify the ticket coordinate.');
      }
      final position = await Geolocator.getCurrentPosition(locationSettings: const LocationSettings(accuracy: LocationAccuracy.best, timeLimit: Duration(seconds: 25)));
      if (position.accuracy > 50) throw _LocationIssue('GPS accuracy is ${position.accuracy.toStringAsFixed(1)} m. Move outdoors and retry.');
      final image = await camera.takePicture();
      await _api.resolveTicket(
        accessToken: session.accessToken,
        reportId: selected.reportId,
        photo: File(image.path),
        latitude: position.latitude,
        longitude: position.longitude,
        gpsAccuracy: position.accuracy,
        capturedAt: DateTime.now().toUtc(),
      );
      if (!mounted) return;
      setState(() => _selected = null);
      await _refreshTickets();
      if (mounted) ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content: Text('Ticket closed successfully.')));
    } on _LocationIssue catch (error) {
      if (mounted) setState(() => _error = error.message);
    } catch (error) {
      if (mounted) setState(() => _error = error.toString());
    } finally {
      if (mounted) setState(() => _capturing = false);
    }
  }

  @override
  void dispose() {
    _email.dispose();
    _password.dispose();
    final camera = _camera;
    if (camera != null) unawaited(camera.dispose());
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final session = _session;
    if (session == null) {
      return Scaffold(
        appBar: AppBar(title: const Text('Field worker login')),
        body: ListView(padding: const EdgeInsets.all(20), children: [
          const SizedBox(height: 30),
          TextField(controller: _email, keyboardType: TextInputType.emailAddress, decoration: const InputDecoration(labelText: 'Worker email', border: OutlineInputBorder())),
          const SizedBox(height: 12),
          TextField(controller: _password, obscureText: true, decoration: const InputDecoration(labelText: 'Password', border: OutlineInputBorder()), onSubmitted: (_) => _login()),
          const SizedBox(height: 16),
          FilledButton(onPressed: _loading ? null : _login, child: Text(_loading ? 'Signing in…' : 'Sign in')),
          if (_error != null) ...[const SizedBox(height: 12), Text(_error!, style: const TextStyle(color: Colors.red))],
        ]),
      );
    }

    final selected = _selected;
    return Scaffold(
      appBar: AppBar(title: Text('Assigned to ${session.name}'), actions: [IconButton(onPressed: _refreshTickets, icon: const Icon(Icons.refresh)), IconButton(onPressed: _logout, tooltip: 'Log out', icon: const Icon(Icons.logout))]),
      body: ListView(padding: const EdgeInsets.all(16), children: [
        if (_error != null) ...[Text(_error!, style: const TextStyle(color: Colors.red)), const SizedBox(height: 10)],
        if (selected != null) ...[
          Text('Complete ticket ${selected.reportId}', style: Theme.of(context).textTheme.titleMedium),
          const SizedBox(height: 10),
          if (_camera != null && _camera!.value.isInitialized)
            ClipRRect(borderRadius: BorderRadius.circular(12), child: AspectRatio(aspectRatio: _camera!.value.aspectRatio, child: CameraPreview(_camera!))),
          const SizedBox(height: 10),
          FilledButton.icon(onPressed: _capturing ? null : _completeSelected, icon: const Icon(Icons.verified_outlined), label: Text(_capturing ? 'Verifying…' : 'Capture proof and close ticket')),
          TextButton(onPressed: _capturing ? null : () => setState(() => _selected = null), child: const Text('Back to tickets')),
        ] else ...[
          if (_loading) const Center(child: CircularProgressIndicator()),
          if (!_loading && _tickets.isEmpty) const Padding(padding: EdgeInsets.symmetric(vertical: 30), child: Text('No open tickets are assigned to you.', textAlign: TextAlign.center)),
          for (final ticket in _tickets)
            Card(child: ListTile(
              leading: const Icon(Icons.construction_outlined, color: _teal),
              title: Text(ticket.reportId),
              subtitle: Text('${ticket.latitude.toStringAsFixed(6)}, ${ticket.longitude.toStringAsFixed(6)}\n${ticket.status}'),
              isThreeLine: true,
              trailing: const Icon(Icons.chevron_right),
              onTap: () {
                setState(() => _selected = ticket);
                unawaited(_ensureCamera());
              },
            )),
        ],
      ]),
    );
  }
}

class ReportCaptureScreen extends StatefulWidget {
  const ReportCaptureScreen({super.key});

  @override
  State<ReportCaptureScreen> createState() => _ReportCaptureScreenState();
}

class _ReportCaptureScreenState extends State<ReportCaptureScreen>
    with WidgetsBindingObserver {
  final PotholeDetector _detector = PotholeDetector();
  final CivicPulseApi _api = CivicPulseApi();
  final Uuid _uuid = const Uuid();

  CameraController? _camera;
  File? _photo;
  DateTime? _capturedAt;
  String? _deviceReportId;
  String? _citizenToken;
  PotholeDetection? _detection;
  Position? _position;
  ReportReceipt? _receipt;
  String? _cameraError;
  String? _modelError;
  String? _actionError;
  bool _modelLoading = true;
  bool _cameraLoading = true;
  bool _processing = false;
  bool _uploading = false;
  double _uploadProgress = 0;

  bool get _canUpload =>
      _photo != null &&
      _detection?.accepted == true &&
      _position != null &&
      _receipt == null &&
      !_processing &&
      !_uploading;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    unawaited(_initializeDetector());
    unawaited(_initializeCamera());
  }

  Future<void> _initializeDetector() async {
    try {
      await _detector.initialize();
      if (!mounted) return;
      setState(() {
        _modelLoading = false;
        _modelError = null;
      });
    } catch (error) {
      if (!mounted) return;
      setState(() {
        _modelLoading = false;
        _modelError = 'Could not load the bundled pothole model: $error';
      });
    }
  }

  Future<void> _initializeCamera() async {
    if (_cameraLoading && _camera != null) return;
    if (mounted) {
      setState(() {
        _cameraLoading = true;
        _cameraError = null;
      });
    }
    try {
      final cameras = await availableCameras();
      if (cameras.isEmpty) {
        throw CameraException('NoCamera', 'No camera is available.');
      }
      final backCamera = cameras.where(
        (camera) => camera.lensDirection == CameraLensDirection.back,
      );
      final controller = CameraController(
        backCamera.isNotEmpty ? backCamera.first : cameras.first,
        ResolutionPreset.high,
        enableAudio: false,
      );
      await controller.initialize();
      if (!mounted) {
        await controller.dispose();
        return;
      }
      final previous = _camera;
      setState(() {
        _camera = controller;
        _cameraLoading = false;
      });
      await previous?.dispose();
    } on CameraException catch (error) {
      if (!mounted) return;
      setState(() {
        _cameraLoading = false;
        _cameraError = _friendlyCameraError(error);
      });
    } catch (error) {
      if (!mounted) return;
      setState(() {
        _cameraLoading = false;
        _cameraError = 'Could not start the camera: $error';
      });
    }
  }

  String _friendlyCameraError(CameraException error) {
    if (error.code == 'CameraAccessDenied' ||
        error.code == 'CameraAccessDeniedWithoutPrompt') {
      return 'Camera permission is needed to capture a pothole. Enable camera access in Android settings.';
    }
    return error.description ?? 'Camera unavailable (${error.code}).';
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    final camera = _camera;
    if (state == AppLifecycleState.inactive ||
        state == AppLifecycleState.paused) {
      _camera = null;
      if (camera != null) {
        unawaited(camera.dispose());
      }
    } else if (state == AppLifecycleState.resumed && _photo == null) {
      unawaited(_initializeCamera());
    }
  }

  Future<void> _captureAndDetect() async {
    final camera = _camera;
    if (_processing ||
        _uploading ||
        camera == null ||
        !camera.value.isInitialized ||
        _modelLoading ||
        _modelError != null) {
      return;
    }

    setState(() {
      _processing = true;
      _actionError = null;
      _photo = null;
      _position = null;
      _detection = null;
      _receipt = null;
    });

    try {
      final image = await camera.takePicture();
      final capturedAt = DateTime.now().toUtc();
      final photo = File(image.path);
      final reportId = _uuid.v4();
      if (!mounted) return;
      setState(() {
        _photo = photo;
        _capturedAt = capturedAt;
        _deviceReportId = reportId;
        _citizenToken = _newCitizenToken();
      });

      final detection = await _detector.detect(photo);
      if (!mounted) return;
      setState(() => _detection = detection);
      if (!detection.accepted) {
        setState(() {
          _actionError = 'No pothole reached the 70% detection threshold. Retake a clear road photo to try again.';
        });
        return;
      }

      await _acquireLocation();
    } on _LocationIssue catch (error) {
      if (mounted) setState(() => _actionError = error.message);
    } on TimeoutException {
      if (mounted) {
        setState(
          () => _actionError =
              'GPS timed out. Check location services and retry GPS.',
        );
      }
    } catch (error) {
      if (mounted) {
        setState(() => _actionError = 'Capture or detection failed: $error');
      }
    } finally {
      if (mounted) setState(() => _processing = false);
    }
  }

  Future<void> _acquireLocation() async {
    if (!await Geolocator.isLocationServiceEnabled()) {
      throw const _LocationIssue(
        'Location services are off. Turn on device location and retry GPS.',
      );
    }

    var permission = await Geolocator.checkPermission();
    if (permission == LocationPermission.denied) {
      permission = await Geolocator.requestPermission();
    }
    if (permission == LocationPermission.denied) {
      throw const _LocationIssue(
        'Location permission was denied. Allow location to attach coordinates to this report.',
      );
    }
    if (permission == LocationPermission.deniedForever) {
      throw const _LocationIssue(
        'Location permission is permanently denied. Enable it in Android app settings.',
      );
    }

    final position = await Geolocator.getCurrentPosition(
      locationSettings: const LocationSettings(
        accuracy: LocationAccuracy.best,
        timeLimit: Duration(seconds: 25),
      ),
    );
    if (position.accuracy > _minimumGpsAccuracyMetres) {
      throw _LocationIssue(
        'GPS accuracy is ${position.accuracy.toStringAsFixed(1)} m. '
        'Move outdoors and retry; this app requires accuracy of '
        '${_minimumGpsAccuracyMetres.toStringAsFixed(0)} m or better.',
      );
    }
    if (mounted) {
      setState(() {
        _position = position;
        _actionError = null;
      });
    }
  }

  Future<void> _retryGps() async {
    if (_processing || _detection?.accepted != true) return;
    setState(() {
      _processing = true;
      _actionError = null;
    });
    try {
      await _acquireLocation();
    } on _LocationIssue catch (error) {
      if (mounted) setState(() => _actionError = error.message);
    } on TimeoutException {
      if (mounted) {
        setState(
          () => _actionError =
              'GPS timed out. Check location services and retry.',
        );
      }
    } catch (error) {
      if (mounted) {
        setState(() => _actionError = 'Could not obtain GPS: $error');
      }
    } finally {
      if (mounted) setState(() => _processing = false);
    }
  }

  Future<void> _upload() async {
    if (!_canUpload) return;
    final photo = _photo!;
    final position = _position!;
    final detection = _detection!;
    final capturedAt = _capturedAt!;
    final deviceReportId = _deviceReportId!;

    setState(() {
      _uploading = true;
      _uploadProgress = 0;
      _actionError = null;
    });
    try {
      final receipt = await _api.uploadReport(
        photo: photo,
        latitude: position.latitude,
        longitude: position.longitude,
        gpsAccuracy: position.accuracy,
        capturedAt: capturedAt,
        detectionConfidence: detection.confidence,
        deviceReportId: deviceReportId,
        receiptToken: _citizenToken!,
        onProgress: (progress) {
          if (mounted) setState(() => _uploadProgress = progress);
        },
      );
      if (mounted) setState(() => _receipt = receipt);
    } catch (error) {
      if (mounted) setState(() => _actionError = error.toString());
    } finally {
      if (mounted) setState(() => _uploading = false);
    }
  }

  void _retakePhoto() {
    if (_processing || _uploading) return;
    setState(() {
      _photo = null;
      _capturedAt = null;
      _deviceReportId = null;
      _citizenToken = null;
      _detection = null;
      _position = null;
      _receipt = null;
      _actionError = null;
      _uploadProgress = 0;
    });
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    final camera = _camera;
    if (camera != null) unawaited(camera.dispose());
    unawaited(_detector.close());
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Scaffold(
      appBar: AppBar(
        titleSpacing: 20,
        title: const Row(
          children: [
            Icon(Icons.radar_rounded, color: _teal),
            SizedBox(width: 9),
            Text(
              'CivicPulse',
              style: TextStyle(fontWeight: FontWeight.w800, color: _navy),
            ),
          ],
        ),
        actions: [
          Container(
            margin: const EdgeInsets.only(right: 18),
            padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
            decoration: BoxDecoration(
              color: const Color(0xFFEAF5F1),
              borderRadius: BorderRadius.circular(20),
            ),
            child: const Row(
              children: [
                Icon(Icons.shield_outlined, size: 15, color: _teal),
                SizedBox(width: 5),
                Text(
                  'AI verified',
                  style: TextStyle(
                    color: _teal,
                    fontSize: 11,
                    fontWeight: FontWeight.w700,
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
      body: SafeArea(
        child: Center(
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 680),
            child: ListView(
              padding: const EdgeInsets.fromLTRB(18, 18, 18, 26),
              children: [
                Text(
                  'Report a pothole',
                  style: theme.textTheme.headlineSmall?.copyWith(
                    color: _navy,
                    fontWeight: FontWeight.w800,
                  ),
                ),
                const SizedBox(height: 6),
                Text(
                  'Capture the road with the camera. The on-device model checks it before anything is uploaded.',
                  style: theme.textTheme.bodyMedium?.copyWith(
                    color: const Color(0xFF71818A),
                    height: 1.45,
                  ),
                ),
                const SizedBox(height: 18),
                _buildCameraPanel(),
                const SizedBox(height: 14),
                _buildDetectionCard(),
                if (_actionError != null) ...[
                  const SizedBox(height: 12),
                  _MessageCard(message: _actionError!, isError: true),
                ],
                if (_receipt != null) ...[
                  const SizedBox(height: 12),
                  _MessageCard(
                    message:
                        'Report submitted successfully.\n'
                        'Ticket: ${_receipt!.reportId}\n'
                        'Location: ${_receipt!.latitude.toStringAsFixed(6)}, '
                        '${_receipt!.longitude.toStringAsFixed(6)}\n'
                        'GPS accuracy: ${_receipt!.gpsAccuracy.toStringAsFixed(1)} m',
                    isError: false,
                  ),
                  const SizedBox(height: 8),
                  SelectableText(
                    'Private receipt code: ${_receipt!.citizenToken}',
                    style: theme.textTheme.bodySmall?.copyWith(
                      color: _navy,
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                  const SizedBox(height: 4),
                  Text(
                    'Keep this code private. On the CivicPulse website, open “Check a report” and enter it with the ticket number to see status and the resolution photo.',
                    style: theme.textTheme.bodySmall?.copyWith(
                      color: const Color(0xFF71818A),
                      height: 1.4,
                    ),
                  ),
                ],
                if (_uploading) ...[
                  const SizedBox(height: 12),
                  ClipRRect(
                    borderRadius: BorderRadius.circular(5),
                    child: LinearProgressIndicator(
                      value: _uploadProgress > 0 ? _uploadProgress : null,
                      minHeight: 7,
                      color: _teal,
                      backgroundColor: const Color(0xFFDCEAE6),
                    ),
                  ),
                  const SizedBox(height: 6),
                  Text(
                    _uploadProgress > 0
                        ? 'Uploading ${(_uploadProgress * 100).round()}%…'
                        : 'Connecting securely…',
                    textAlign: TextAlign.center,
                    style: theme.textTheme.bodySmall?.copyWith(color: _teal),
                  ),
                ],
                const SizedBox(height: 16),
                _buildActions(),
                const SizedBox(height: 18),
                const _PrivacyNote(),
              ],
            ),
          ),
        ),
      ),
    );
  }

  Widget _buildCameraPanel() {
    final photo = _photo;
    final camera = _camera;
    Widget image;
    if (photo != null) {
      image = Image.file(photo, fit: BoxFit.cover);
    } else if (camera?.value.isInitialized == true) {
      image = CameraPreview(camera!);
    } else {
      image = ColoredBox(
        color: const Color(0xFF172B37),
        child: Center(
          child: Padding(
            padding: const EdgeInsets.all(24),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                Icon(
                  _cameraError == null
                      ? Icons.camera_alt_outlined
                      : Icons.no_photography_outlined,
                  size: 42,
                  color: Colors.white70,
                ),
                const SizedBox(height: 10),
                Text(
                  _cameraLoading
                      ? 'Starting camera…'
                      : _cameraError ?? 'Camera is unavailable.',
                  textAlign: TextAlign.center,
                  style: const TextStyle(color: Colors.white70),
                ),
                if (!_cameraLoading && _cameraError != null) ...[
                  const SizedBox(height: 12),
                  TextButton(
                    onPressed: _initializeCamera,
                    child: const Text('Try camera again'),
                  ),
                ],
              ],
            ),
          ),
        ),
      );
    }

    return ClipRRect(
      borderRadius: BorderRadius.circular(18),
      child: AspectRatio(
        aspectRatio: 4 / 3,
        child: Stack(
          fit: StackFit.expand,
          children: [
            image,
            Positioned(
              left: 12,
              top: 12,
              child: DecoratedBox(
                decoration: BoxDecoration(
                  color: Colors.black54,
                  borderRadius: BorderRadius.circular(20),
                ),
                child: Padding(
                  padding: const EdgeInsets.symmetric(
                    horizontal: 10,
                    vertical: 6,
                  ),
                  child: Text(
                    photo == null ? 'LIVE CAMERA' : 'CAPTURED PHOTO',
                    style: const TextStyle(
                      color: Colors.white,
                      fontSize: 9,
                      letterSpacing: 1,
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                ),
              ),
            ),
            if (_processing)
              ColoredBox(
                color: Colors.black45,
                child: Center(
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      const CircularProgressIndicator(color: Colors.white),
                      const SizedBox(height: 13),
                      Text(
                        _photo == null
                            ? 'Checking the photo and GPS…'
                            : _position == null
                            ? 'Getting a precise GPS fix…'
                            : 'Processing…',
                        style: const TextStyle(color: Colors.white),
                      ),
                    ],
                  ),
                ),
              ),
          ],
        ),
      ),
    );
  }

  Widget _buildDetectionCard() {
    final detection = _detection;
    final position = _position;
    final accepted = detection?.accepted == true;
    final color = detection == null
        ? const Color(0xFF72838B)
        : accepted
        ? _teal
        : const Color(0xFFC07631);

    return Container(
      padding: const EdgeInsets.all(15),
      decoration: BoxDecoration(
        color: Colors.white,
        border: Border.all(color: const Color(0xFFE6ECEA)),
        borderRadius: BorderRadius.circular(13),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Icon(
                detection == null
                    ? Icons.center_focus_strong
                    : accepted
                    ? Icons.verified_rounded
                    : Icons.info_outline,
                color: color,
                size: 19,
              ),
              const SizedBox(width: 8),
              Expanded(
                child: Text(
                  _modelError != null
                      ? 'Detection unavailable'
                      : _modelLoading
                      ? 'Loading the on-device model…'
                      : detection == null
                      ? 'Waiting for camera capture'
                      : accepted
                      ? 'Pothole detected'
                      : 'Pothole not confirmed',
                  style: TextStyle(fontWeight: FontWeight.w700, color: color),
                ),
              ),
              if (detection != null)
                Text(
                  '${(detection.confidence * 100).toStringAsFixed(1)}%',
                  style: TextStyle(
                    color: color,
                    fontWeight: FontWeight.w800,
                    fontSize: 16,
                  ),
                ),
            ],
          ),
          const SizedBox(height: 6),
          Text(
            _modelError ??
                (detection == null
                    ? 'A report can be sent only when the model confidence is at least 70%.'
                    : 'Detection threshold: '
                          '${(detection.threshold * 100).toStringAsFixed(0)}%'),
            style: const TextStyle(
              color: Color(0xFF7C8B91),
              fontSize: 12,
              height: 1.45,
            ),
          ),
          if (accepted && position != null) ...[
            const Divider(height: 22),
            Row(
              children: [
                const Icon(Icons.my_location, size: 16, color: _teal),
                const SizedBox(width: 7),
                Expanded(
                  child: Text(
                    '${position.latitude.toStringAsFixed(6)}, '
                    '${position.longitude.toStringAsFixed(6)}',
                    style: const TextStyle(
                      color: _navy,
                      fontSize: 12,
                      fontWeight: FontWeight.w600,
                    ),
                  ),
                ),
                Text(
                  '±${position.accuracy.toStringAsFixed(1)} m',
                  style: const TextStyle(
                    color: Color(0xFF69817B),
                    fontSize: 11,
                  ),
                ),
              ],
            ),
          ],
        ],
      ),
    );
  }

  Widget _buildActions() {
    final cameraReady = _camera?.value.isInitialized == true;
    if (_photo == null) {
      return SizedBox(
        height: 52,
        child: FilledButton.icon(
          onPressed:
              cameraReady &&
                  !_cameraLoading &&
                  !_modelLoading &&
                  _modelError == null &&
                  !_processing
              ? _captureAndDetect
              : null,
          style: FilledButton.styleFrom(
            backgroundColor: _teal,
            foregroundColor: Colors.white,
            shape: RoundedRectangleBorder(
              borderRadius: BorderRadius.circular(13),
            ),
          ),
          icon: const Icon(Icons.camera_alt_outlined),
          label: Text(
            _modelLoading
                ? 'Preparing camera and model…'
                : 'Capture road photo',
            style: const TextStyle(fontWeight: FontWeight.w700),
          ),
        ),
      );
    }

    if (_receipt != null) {
      return SizedBox(
        height: 48,
        child: OutlinedButton.icon(
          onPressed: _retakePhoto,
          icon: const Icon(Icons.camera_alt_outlined),
          label: const Text('Capture another report'),
        ),
      );
    }

    return Row(
      children: [
        Expanded(
          child: OutlinedButton.icon(
            onPressed: _processing || _uploading ? null : _retakePhoto,
            icon: const Icon(Icons.refresh),
            label: const Text('Retake'),
            style: OutlinedButton.styleFrom(
              minimumSize: const Size.fromHeight(50),
              shape: RoundedRectangleBorder(
                borderRadius: BorderRadius.circular(13),
              ),
            ),
          ),
        ),
        if (_detection?.accepted == true && _position == null) ...[
          const SizedBox(width: 9),
          Expanded(
            child: OutlinedButton.icon(
              onPressed: _processing || _uploading ? null : _retryGps,
              icon: const Icon(Icons.my_location),
              label: const Text('Retry GPS'),
              style: OutlinedButton.styleFrom(
                minimumSize: const Size.fromHeight(50),
                foregroundColor: _teal,
              ),
            ),
          ),
        ],
        if (_canUpload) ...[
          const SizedBox(width: 9),
          Expanded(
            flex: 2,
            child: FilledButton.icon(
              onPressed: _uploading ? null : _upload,
              style: FilledButton.styleFrom(
                backgroundColor: _teal,
                foregroundColor: Colors.white,
                minimumSize: const Size.fromHeight(50),
                shape: RoundedRectangleBorder(
                  borderRadius: BorderRadius.circular(13),
                ),
              ),
              icon: const Icon(Icons.cloud_upload_outlined),
              label: const Text(
                'Submit report',
                style: TextStyle(fontWeight: FontWeight.w700),
              ),
            ),
          ),
        ],
      ],
    );
  }
}

class _LocationIssue implements Exception {
  const _LocationIssue(this.message);

  final String message;
}

class _MessageCard extends StatelessWidget {
  const _MessageCard({required this.message, required this.isError});

  final String message;
  final bool isError;

  @override
  Widget build(BuildContext context) {
    final color = isError ? const Color(0xFFA84F43) : const Color(0xFF377A62);
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(13),
      decoration: BoxDecoration(
        color: isError ? const Color(0xFFFFF3F0) : const Color(0xFFEDF7F1),
        border: Border.all(
          color: isError ? const Color(0xFFF1D8D2) : const Color(0xFFD9EBDF),
        ),
        borderRadius: BorderRadius.circular(10),
      ),
      child: Text(
        message,
        style: TextStyle(color: color, fontSize: 12, height: 1.5),
      ),
    );
  }
}

class _PrivacyNote extends StatelessWidget {
  const _PrivacyNote();

  @override
  Widget build(BuildContext context) {
    return const Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Icon(Icons.lock_outline, color: Color(0xFF77908A), size: 15),
        SizedBox(width: 7),
        Expanded(
          child: Text(
            'Only new camera captures are checked. Photos are sent only after '
            'pothole detection and a usable GPS fix.',
            style: TextStyle(
              color: Color(0xFF7D8B8E),
              fontSize: 11,
              height: 1.45,
            ),
          ),
        ),
      ],
    );
  }
}
