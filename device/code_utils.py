"""
ROK Retail Analytics — Device Utility Classes

Provides core utility classes used by the edge device pipeline:
  - VideoRecorder: Records inference-overlayed video clips (10-min segments via ffmpeg)
  - FootfallDataSaver: Saves footfall counting data as JSON
  - BoundingBoxHandler: Validates bounding boxes against configurable limits
  - HeatmapBBoxListAppender: Collects bounding boxes for heatmap generation
  - HeatmapBBoxDataSaver: Saves heatmap bounding box data as JSON
  - DebugDisplay: Renders debug overlay frames with stats, tracking lines, and logos
"""

import cv2
import numpy as np
import time
import json
from datetime import datetime
import os
import shlex
import subprocess as sp

# video saving
class VideoRecorder:
    def __init__(self, video_saving_dir, video_temp_saving_dir, video_input, store_code, saving_fps, store_cam):
        self.video_saving_dir = video_saving_dir
        self.video_temp_saving_dir = video_temp_saving_dir
        self.video_input = video_input
        self.store_code = store_code
        self.saving_fps = saving_fps
        self.store_cam = store_cam
        self.process = None
        self.start_time_record = time.time()
        os.makedirs(self.video_saving_dir, exist_ok=True)

        # Start the first recording process
        self._start_new_process()

    def handle_video_recording(self, insights_img):
        # Check if 10 minutes have passed
        if abs(time.time() - self.start_time_record) > 600:
            self._save_and_close_process()
            self._start_new_process()

        else:
            self.process.stdin.write(insights_img.tobytes())

    def close(self):
        """Ensure the ongoing process is properly closed and the last video is saved."""
        if self.process:
            self._save_and_close_process()

    def _save_and_close_process(self):
        """Internal function to close and save the current video."""
        if self.process is not None:
            self.process.stdin.close()
            self.process.wait()
            self.process.terminate()
            self.process = None

        # Move video files from /tmp to the saving directory
        os.system(f'mv /tmp/*mp4 {self.video_saving_dir}')

    def _start_new_process(self):
        """Internal function to start a new recording process."""
        saving_start_date_time = datetime.now().strftime('%Y-%m-%d_%H-%M-%S')

        if 'video' in self.store_cam:
            output_filename = os.path.join(
                self.video_temp_saving_dir,
                f"STORE_{self.store_code}_{self.video_input.split('/')[-1].split('.')[0]}_{saving_start_date_time}_result.mp4"
            )
        else:
            output_filename = os.path.join(
                self.video_temp_saving_dir,
                f'STORE_{self.store_code}_{saving_start_date_time}_result.mp4'
            )

        self.process = sp.Popen(
            shlex.split(
                f'/usr/bin/ffmpeg -hide_banner -loglevel error -y -s 400x400 -pixel_format bgr24 -f rawvideo -r {self.saving_fps} -i pipe: -vcodec libx264 -pix_fmt yuv420p -crf 24 {output_filename}'
            ),
            stdin=sp.PIPE
        )
        self.start_time_record = time.time()

# footfall json saving
class FootfallDataSaver:
    def __init__(self, store_code, CAMERA_NAME, DEVICE_SERIAL_ID,data_obj,json_storage_location='/tmp/footfall_storage/'):
        self.store_code = store_code
        self.camera_name = CAMERA_NAME
        self.device_serial_id = DEVICE_SERIAL_ID
        self.json_storage_location = json_storage_location
        os.makedirs(self.json_storage_location, exist_ok=True)
        self.data_obj = data_obj

    def saving_footfall_json(self, curr_dict):
        current_date_time = curr_dict["current_date_time"]
        positive_count = curr_dict["positive_count"]
        negative_count = curr_dict["negative_count"]
        ignore_count = curr_dict["ignore_count"]
        extended_positive_count = curr_dict["extended_positive_count"]
        extended_negative_count = curr_dict["extended_negative_count"]
        extended_ignore_count = curr_dict["extended_ignore_count"]
        interval_based_detection_count = curr_dict["interval_based_detection_count"]
        fps = curr_dict["fps"]

        data_dict = {
            'date_time': current_date_time,
            'device_serial_id': self.device_serial_id,
            'store_code': self.store_code,
            'camera_no': self.camera_name,
            'count': positive_count,
            'opp_count': negative_count,
            'ignore_count': ignore_count,
            'extended_count': extended_positive_count,
            'extended_opp_count': extended_negative_count,
            'extended_ignore_count': extended_ignore_count,
            'interval_detection_count': interval_based_detection_count,
            'fps': fps
        }

        filename = f'{self.json_storage_location}/{self.store_code}_{self.camera_name}_{current_date_time.replace(" ", "_").replace(":", "-")}.json'
        with open(filename, "w") as outfile:
            json.dump(data_dict, outfile, indent=4)

    def save_json_data(self, old_footfall_dict, centroid_tracker, interval_based_detection_count, fps):
        current_date_time = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        footfall_count = int(self.data_obj.get_value('count'))
        self.data_obj.add_value('count', 0)

        data_dict = {
            'current_date_time': current_date_time,
            'positive_count': footfall_count,
            'negative_count': centroid_tracker.negative_direction_count - old_footfall_dict["negative_count"],
            'ignore_count': centroid_tracker.ignore_count - old_footfall_dict["ignore_count"],
            'extended_positive_count': centroid_tracker.extended_positive_direction_count - old_footfall_dict["extended_positive_count"],
            'extended_negative_count': centroid_tracker.extended_negative_direction_count - old_footfall_dict["extended_negative_count"],
            'extended_ignore_count': centroid_tracker.extended_ignore_count - old_footfall_dict["extended_ignore_count"],
            'interval_based_detection_count': interval_based_detection_count - old_footfall_dict["interval_based_detection_count"],
            'fps': fps
        }
        self.saving_footfall_json(data_dict)

        # for saving the old or current data
        ori_data = {
            'current_date_time': current_date_time,
            'positive_count': centroid_tracker.positive_direction_count,
            'negative_count': centroid_tracker.negative_direction_count,
            'ignore_count': centroid_tracker.ignore_count,
            'extended_positive_count': centroid_tracker.extended_positive_direction_count,
            'extended_negative_count': centroid_tracker.extended_negative_direction_count,
            'extended_ignore_count': centroid_tracker.extended_ignore_count,
            'interval_based_detection_count': interval_based_detection_count,
            'fps': fps
        }
  
        
        return ori_data

# bounding box checker
class BoundingBoxHandler:
    def __init__(self, bbox_x_limit, bbox_y_limit):
        """
        - bbox_x_limit: (upper_x_limit, lower_x_limit, max_width, min_width)
        - bbox_y_limit: (upper_y_limit, lower_y_limit, max_height, min_height)
        """
        self.bbox_x_limit = bbox_x_limit
        self.bbox_y_limit = bbox_y_limit

    def calculate_centroid(self, bbox):
        """Calculate the centroid of a bounding box."""
        c_x = int((bbox[0] + bbox[2]) / 2)
        c_y = int((bbox[1] + bbox[3]) / 2)
        return c_x, c_y

    def is_valid_bbox(self, bbox):
        """Check if a bounding box is valid based on centroid and size limits."""
        centroid_x, centroid_y = self.calculate_centroid(bbox)
        height = int(bbox[3] - bbox[1])
        width = int(bbox[2] - bbox[0])
        
        return ((self.bbox_x_limit[1] <= centroid_x < self.bbox_x_limit[0]) and
            (self.bbox_y_limit[1] <= centroid_y < self.bbox_y_limit[0]) and
            (self.bbox_y_limit[3] <= height < self.bbox_y_limit[2]) and
            (self.bbox_x_limit[3] <= width < self.bbox_x_limit[2]))

# heatmap bbox list appender
class HeatmapBBoxListAppender:
    def __init__(self):
        """
        - initialize the bbox_list
        """

        self.bbox_list = []

    def add_bbox(self, bbox):
        """
        Appends a bounding box to the list.
        """
        self.bbox_list.append(bbox)

    def clear_bbox_list(self):
        """
        Clears the current list of bounding boxes.
        """
        self.bbox_list.clear()

    def get_bbox_list(self):
        """
        Returns the current list of bounding boxes.
        """
        return self.bbox_list

#heatmap bbox_saver
class HeatmapBBoxDataSaver:
    def __init__(self, store_code, camera_name, device_serial_id, cropping_coords, base_frame_size, heatmap_start, json_storage_location='/tmp/heatmap_storage/'):
        """
        - store_code: Unique identifier for the store.
        - camera_name: Name/ID of the camera.
        - device_serial_id: Serial ID of the recording device.
        - json_storage_location: Directory for saving JSON files.
        """
        self.store_code = store_code
        self.camera_name = camera_name
        self.device_serial_id = device_serial_id
        self.cropping_coords = cropping_coords
        self.base_frame_size = base_frame_size
        self.heatmap_start = heatmap_start
        self.json_storage_location = json_storage_location
        os.makedirs(self.json_storage_location, exist_ok=True)

    def save_bbox_data(self, bbox_list, fps):
        """
        Saves bounding box data along with other relevant information to a JSON file.
        
        - curr_dict: Contains information about footfall or other relevant data.
        - bbox_list: The list of important bounding boxes.
        """
        if self.heatmap_start:
            current_date_time = datetime.now().strftime('%Y-%m-%d_%H-%M-%S')


            data_dict = {
                'date_time': current_date_time,
                'device_serial_id': self.device_serial_id,
                'store_code': self.store_code,
                'camera_no': self.camera_name,
                'image_size' : self.base_frame_size,
                'cropping_coord' : self.cropping_coords,
                'bbox_list': bbox_list,
                'fps' : fps
            }

            filename = f'{self.json_storage_location}/{self.store_code}_{self.camera_name}_{current_date_time}.json'
            with open(filename, "w") as outfile:
                json.dump(data_dict, outfile, indent=4)
        else:
            pass

        return True


# debug display frames
class DebugDisplay:
    def __init__(self, line, skip_frame, logo_path):
        self.line = line
        self.skip_frame = skip_frame

        # Load and resize the logo
        self.logo = cv2.imread(logo_path, -1)
        self.logo = cv2.resize(self.logo, (100, 100))
        self.alpha_s = self.logo[:, :, 3] / 255.0
        self.alpha_l = 1.0 - self.alpha_s
        self.alpha_y1, self.alpha_y2 = 300, 400  # Coordinates for y-axis
        self.alpha_x1, self.alpha_x2 = 0, 100  # Coordinates for x-axis

    def display_debug_info(self, resized_frame, objects, object_start_time, imp_bbox_lists, motion_confirm, load_average, ram, swap_memory, cpu, fps, centroid_tracker):
        
        resized_frame_temp = resized_frame.copy()

        # Set motion status string based on motion confirmation
        motion_status_str, od_circle_color = ["OD", (0, 51, 255)] if motion_confirm else ["motion", (51, 255, 102)]

        # Draw the predefined line on the frame
        cv2.line(resized_frame_temp, self.line[0], self.line[1], (0, 0, 255), 2)

        # Draw bounding boxes if available
        for bboxes in imp_bbox_lists:
            cv2.rectangle(resized_frame_temp, (bboxes[0], bboxes[1]), (bboxes[2], bboxes[3]), (250, 0, 0), 1)

        # Process each detected object
        if objects:
            for objectID, centroid in objects.items():
                text = f"ID {objectID}"
                obj_time = int(time.time() - object_start_time[objectID])

                # Draw rectangle and text for each object's centroid
                cv2.rectangle(resized_frame_temp, (centroid[0] - 10, centroid[1] - 20), 
                            (centroid[0] + 30, centroid[1] - 10), (100, 50, 100), -1)
                cv2.putText(resized_frame_temp, f"{text} T{obj_time}", (centroid[0] - 10, centroid[1] - 10),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 0, 0), 1)
                cv2.circle(resized_frame_temp, (centroid[0], centroid[1]), 4, (0, 255, 0), -1)

                # Draw line from starting position to current centroid
                start_point = centroid_tracker.startCentroid[objectID]
                cv2.line(resized_frame_temp, tuple(start_point), tuple(centroid), (0, 0, 255), 1)

        # Create an image for insights overlay
        insights_img = np.full((400, 400, 3), (0, 138, 230), dtype=np.uint8)

        # Center the resized frame onto the insights image
        start_x = (400 - 300) // 2
        start_y = (400 - 300) // 2
        insights_img[start_y:start_y + 300, start_x:start_x + 300, :] = resized_frame_temp

        # Display various system stats like FPS, RAM, etc.
        cv2.putText(insights_img, f'FPS {round(fps, 1)} SF {self.skip_frame}  :: {motion_status_str}',
                    (60, 15), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (255, 255, 255), 1)
        cv2.putText(insights_img, f'LA {load_average} :: RAM {ram} SM {swap_memory} Temp {cpu}', 
                    (60, 40), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (255, 255, 255), 1)
        cv2.circle(insights_img, (230, 12), 7, od_circle_color, -1)

        cv2.putText(insights_img, f'COUNT = +{centroid_tracker.positive_direction_count}   - {centroid_tracker.negative_direction_count}',
                    (110, 370), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
        cv2.putText(insights_img, f'EXTENDED COUNT = +{centroid_tracker.extended_positive_direction_count}   - {centroid_tracker.extended_negative_direction_count}',
                    (110, 390), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)

        #putting logo
        for c in range(0, 3):
            insights_img[self.alpha_y1:self.alpha_y2, self.alpha_x1:self.alpha_x2, c] = (
                self.alpha_s * self.logo[:, :, c] + self.alpha_l * insights_img[self.alpha_y1:self.alpha_y2, self.alpha_x1:self.alpha_x2, c])

        return insights_img
