#!/usr/bin/env python3
from flask import Flask, render_template, jsonify, request
from flask_socketio import SocketIO, emit
import paho.mqtt.client as mqtt
import json
import time
import os
from datetime import datetime
from collections import deque

app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'arduino_dashboard_secret_2024')
socketio = SocketIO(app, cors_allowed_origins="*")

# MQTT config (usar env vars si despliegas)
MQTT_BROKER = os.environ.get('MQTT_BROKER', 'b185a6463a5644f4bce2ebf37879b755.s1.eu.hivemq.cloud')
MQTT_PORT = int(os.environ.get('MQTT_PORT', 8883))
MQTT_USER = os.environ.get('MQTT_USER', 'useer')
MQTT_PASSWORD = os.environ.get('MQTT_PASSWORD', 'User1234')
MQTT_USE_SSL = os.environ.get('MQTT_USE_SSL', 'true').lower() == 'true'

TOPIC_DISTANCE = "arduino/sensor/distance"
TOPIC_LED_COMMAND = "arduino/led/command"
TOPIC_STATUS = "arduino/status"

# Estado
distancia_actual = None     # número o None
obstaculo_actual = False    # boolean
estado_led = False
estado_sistema = "offline"
historial = deque(maxlen=50)

# MQTT client
mqtt_client = mqtt.Client(client_id="flask_dashboard_web", clean_session=True)
mqtt_client.username_pw_set(MQTT_USER, MQTT_PASSWORD)
if MQTT_USE_SSL:
    mqtt_client.tls_set()

def on_connect(client, userdata, flags, rc):
    if rc == 0:
        print("✓ Flask conectado a MQTT")
        client.subscribe(TOPIC_DISTANCE)
        client.subscribe(TOPIC_STATUS)
        print(f"✓ Suscrito a: {TOPIC_DISTANCE}")
        print(f"✓ Suscrito a: {TOPIC_STATUS}")
    else:
        print(f"✗ Error de conexión MQTT. Código: {rc}")

def on_message(client, userdata, msg):
    global distancia_actual, obstaculo_actual, estado_sistema, historial
    try:
        if msg.topic == TOPIC_DISTANCE:
            data = json.loads(msg.payload.decode('utf-8'))
            distancia_actual = data.get('distance', None)
            obstaculo_actual = bool(data.get('obstacle_detected', False))
            timestamp = data.get('timestamp', time.time())
            tstr = datetime.fromtimestamp(timestamp).strftime('%H:%M:%S')

            # Si llega data de sensor, asumimos sistema online
            if estado_sistema != "online":
                estado_sistema = "online"
                socketio.emit('status_update', {'status': 'online'})

            if obstaculo_actual:
                print("🚨 Obstáculo detectado")
            elif distancia_actual is not None:
                print(f"📊 Distancia: {distancia_actual} cm")
            else:
                print("✓ Sin obstáculo")

            historial.append({
                'distance': distancia_actual,
                'obstacle': obstaculo_actual,
                'timestamp': timestamp,
                'time': tstr
            })

            socketio.emit('distance_update', {
                'distance': distancia_actual,
                'obstacle': obstaculo_actual,
                'timestamp': timestamp,
                'time': tstr
            })

        elif msg.topic == TOPIC_STATUS:
            data = json.loads(msg.payload.decode('utf-8'))
            estado_sistema = data.get('status', 'unknown')
            print(f"📡 Estado sistema: {estado_sistema}")
            socketio.emit('status_update', {'status': estado_sistema})

    except Exception as e:
        print(f"✗ Error procesando mensaje MQTT: {e}")

def on_disconnect(client, userdata, rc):
    if rc != 0:
        print(f"⚠ Desconexión inesperada de MQTT")

mqtt_client.on_connect = on_connect
mqtt_client.on_message = on_message
mqtt_client.on_disconnect = on_disconnect

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/api/distance')
def get_distance():
    return jsonify({
        'distance': distancia_actual,
        'obstacle': obstaculo_actual,
        'timestamp': time.time()
    })

@app.route('/api/history')
def get_history():
    return jsonify({'history': list(historial)})

@app.route('/api/led/<action>', methods=['POST'])
def control_led(action):
    global estado_led

        # marcar sistema online si estaba offline
    if estado_sistema != "online":
        estado_sistema = "online"
        socketio.emit('status_update', {'status': 'online'})
    action = action.lower()
    if action in ['on', '1', 'true']:
        comando = "ON"
        estado_led = True
    elif action in ['off', '0', 'false']:
        comando = "OFF"
        estado_led = False
    else:
        return jsonify({'error': 'Acción inválida'}), 400

    mensaje = json.dumps({'command': comando})
    mqtt_client.publish(TOPIC_LED_COMMAND, mensaje)
    print(f"💡 Comando LED enviado vía MQTT: {comando}")

    return jsonify({'success': True, 'led_state': estado_led, 'command': comando})

@app.route('/api/status')
def get_status():
    return jsonify({
        'system_status': estado_sistema,
        'led_state': estado_led,
        'current_distance': distancia_actual,
        'obstacle': obstaculo_actual,
        'mqtt_broker': MQTT_BROKER
    })

@app.route('/health')
def health():
    return jsonify({
        'status': 'ok',
        'mqtt_connected': mqtt_client.is_connected(),
        'timestamp': time.time()
    })

@socketio.on('connect')
def handle_connect():
    print('✓ Cliente WebSocket conectado')
    emit('status_update', {'status': estado_sistema})
    emit('distance_update', {
        'distance': distancia_actual,
        'obstacle': obstaculo_actual,
        'timestamp': time.time(),
        'time': datetime.now().strftime('%H:%M:%S')
    })

@socketio.on('disconnect')
def handle_disconnect():
    print('✗ Cliente WebSocket desconectado')

@socketio.on('led_control')
def handle_led_control(data):
    global estado_led
    action = data.get('action', '').lower()
    if action in ['on', 'true', '1']:
        comando = "ON"
        estado_led = True
    elif action in ['off', 'false', '0']:
        comando = "OFF"
        estado_led = False
    else:
        emit('error', {'message': 'Acción inválida'})
        return

    mensaje = json.dumps({'command': comando})
    mqtt_client.publish(TOPIC_LED_COMMAND, mensaje)
    print(f"💡 Comando LED vía WebSocket: {comando}")
    emit('led_state_update', {'state': estado_led}, broadcast=True)

def iniciar_mqtt():
    try:
        print(f"🌐 Conectando a MQTT: {MQTT_BROKER}:{MQTT_PORT} (SSL={MQTT_USE_SSL})")
        mqtt_client.connect(MQTT_BROKER, MQTT_PORT, 60)
        mqtt_client.loop_start()
        print("✓ Conexión MQTT iniciada")
    except Exception as e:
        print(f"✗ Error conectando a MQTT: {e}")
        print("⚠ Continuará sin MQTT")

if __name__ == '__main__':
    print("\n" + "="*60)
    print("  🌐 Flask Dashboard - IR + LED (MQTT)")
    print("="*60 + "\n")
    iniciar_mqtt()
    port = int(os.environ.get('PORT', 5000))
    print(f"\n✓ Servidor en http://localhost:{port}\n")
    socketio.run(app, host='0.0.0.0', port=port, debug=False, allow_unsafe_werkzeug=True)