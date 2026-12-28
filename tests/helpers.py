from google.transit import gtfs_realtime_pb2


def trip_updates(feed_ts, trips):
    """trips: {trip_id: [(stop_sequence, arrival_ts or None for skipped), ...]}"""
    m = gtfs_realtime_pb2.FeedMessage()
    m.header.gtfs_realtime_version = "2.0"
    m.header.timestamp = feed_ts
    for trip_id, stops in trips.items():
        e = m.entity.add(id=trip_id)
        tu = e.trip_update
        tu.trip.trip_id = trip_id
        tu.trip.start_date = "20261206"
        tu.trip.start_time = "19:00:00"
        tu.trip.route_id = "7"
        tu.timestamp = feed_ts - 5
        for seq, arrival in stops:
            s = tu.stop_time_update.add(stop_sequence=seq, stop_id=f"S{seq}")
            if arrival is None:
                s.schedule_relationship = s.SKIPPED
            else:
                s.arrival.time = arrival
    return m.SerializeToString()


def vehicles(feed_ts, rows):
    m = gtfs_realtime_pb2.FeedMessage()
    m.header.gtfs_realtime_version = "2.0"
    m.header.timestamp = feed_ts
    for vehicle_id, trip_id, seq in rows:
        v = m.entity.add(id=vehicle_id).vehicle
        v.vehicle.id = vehicle_id
        v.trip.trip_id = trip_id
        v.trip.start_date = "20261206"
        v.current_stop_sequence = seq
        v.position.latitude, v.position.longitude = 43.46, -80.52
        v.timestamp = feed_ts - 3
    return m.SerializeToString()
