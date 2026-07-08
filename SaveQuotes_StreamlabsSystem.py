# -*- coding: utf-8 -*-
import clr
clr.AddReference("IronPython.Modules")
clr.AddReference("System")
import os
import sys
import json
import codecs
import re
import csv
import logging
from datetime import datetime
from System.Net import HttpWebRequest, HttpWebResponse, WebClient, WebException
from System.IO import StreamReader, StreamWriter
from System.Text import Encoding

logging.basicConfig(filename=os.path.join(os.path.dirname(__file__), "debug.log"), level=logging.DEBUG)

# import requests
sys.path.append(os.path.join(os.path.dirname(__file__), "lib")) #point at lib folder for classes / references

#---------------------------
#   [Required] Script Information
#---------------------------
ScriptName = "Save Quotes"
Website = "https://twitch.tv/1eft0ver"
Description = "Saves quotes to a CSV file"
Creator = "1eft0ver"
Version = "1.0.2"

#---------------------------
#   Define Global Variables
#---------------------------
settingsFile = os.path.join(os.path.dirname(__file__), "Settings", "save_quotes_settings.json")
defaultCsvPath = os.path.join(os.path.dirname(__file__), "quotes.csv")
settings = {}

class SaveQuotesSettings:
    def __init__(self, settings_file=None):
        try:
            with codecs.open(settings_file, encoding="utf-8-sig", mode="r") as f:
                self.__dict__ = json.load(f, encoding="utf-8")
        except:
            Parent.Log(ScriptName, "Failed to open settings file {}".format(str(e)))
            self.CsvPath = defaultCsvPath
            self.CommandName = "!名言"
            self.CustomMessage = "「{quote}」 by {streamer_name} on {date}, clip: {clip_url}"
            self.EnableClipCreation = False
            self.ClipDuration = 30
            self.TwitchOAuthToken = ""
            self.TwitchClientId = ""

    def Reload(self, json_data):
        self.__dict__ = json.loads(json_data, encoding="utf-8")

    def Save(self, settings_file):
        try:
            with codecs.open(settings_file, encoding="utf-8-sig", mode="w+") as f:
                json.dump(self.__dict__, f, encoding="utf-8")
        except Exception as e:
            Parent.Log(ScriptName, "Failed to save settings: {}".format(str(e)))

# Update global variables
settings = SaveQuotesSettings(settingsFile)

#---------------------------
#   [Required] Initialize Data (Only called on load)
#---------------------------
def ensure_absolute_path(path):
    if not os.path.isabs(path):
        return os.path.abspath(path)
    return path

# Update Init function to use utf-8 encoding instead of utf-8-sig
def Init():
    Parent.Log(ScriptName, "Init function called.")
    global settings
    settings = SaveQuotesSettings(settingsFile)
    settings.CsvPath = ensure_absolute_path(settings.CsvPath)
    settings.CommandName = settings.CommandName if hasattr(settings, 'CommandName') else "!名言"
    settings.CustomMessage = settings.CustomMessage if hasattr(settings, 'CustomMessage') else "「{quote}」 by {streamer_name} on {date}"
    settings.EnableClipCreation = settings.EnableClipCreation if hasattr(settings, 'EnableClipCreation') else False
    settings.ClipDuration = settings.ClipDuration if hasattr(settings, 'ClipDuration') else 30
    settings.TwitchOAuthToken = settings.TwitchOAuthToken if hasattr(settings, 'TwitchOAuthToken') else ""
    settings.TwitchClientId = settings.TwitchClientId if hasattr(settings, 'TwitchClientId') else ""
    settings.Save(settingsFile)
    updateUi()

    # Ensure the directory for the CSV file exists before creating the file
    csv_path = settings.CsvPath
    csv_dir = os.path.dirname(csv_path)
    if not os.path.exists(csv_dir):
        Parent.Log(ScriptName, "Directory not found at {}. Creating directory.".format(csv_dir))
        os.makedirs(csv_dir)

    if not os.path.exists(csv_path):
        Parent.Log(ScriptName, "CSV file not found at {}. Creating file with headers.".format(csv_path))
        with codecs.open(csv_path, mode="w", encoding="utf-8") as csvfile:
            writer = csv.writer(csvfile, lineterminator="\n")
            writer.writerow(["Timestamp", "Username", "Quote", "Clip"])
    else:
        Parent.Log(ScriptName, "CSV file already exists at {}.".format(csv_path))
        # Check if CSV has Clip column, add it if missing (backward compatibility)
        try:
            with codecs.open(csv_path, mode="r", encoding="utf-8") as csvfile:
                reader = csv.reader(csvfile)
                first_row = next(reader, None)
                if first_row and len(first_row) == 3 and "Clip" not in first_row:
                    Parent.Log(ScriptName, "Old CSV format detected. Adding Clip column...")
                    # Read all existing data
                    rows = [["Timestamp", "Username", "Quote", "Clip"]]  # New header
                    # Older files were written without a header row, so the first
                    # row may actually be data. Only drop it if it IS the header.
                    if first_row != ["Timestamp", "Username", "Quote"]:
                        rows.append(first_row + [""])  # First row is data; keep it
                    for row in reader:
                        rows.append(row + [""])  # Add empty Clip column to existing rows
                    # Write back with new column
                    with codecs.open(csv_path, mode="w", encoding="utf-8") as outfile:
                        writer = csv.writer(outfile, lineterminator="\n")
                        writer.writerows(rows)
                    Parent.Log(ScriptName, "Clip column added successfully.")
        except Exception as e:
            Parent.Log(ScriptName, "Error checking/updating CSV format: {}".format(str(e)))

def sanitize_csv_file(file_path):
    if not os.path.exists(file_path):
        logging.error("CSV file not found at {}. Skip sanitizing csv file.".format(file_path))
        return
    
    """Remove BOM from the CSV file if present."""
    with codecs.open(file_path, 'r', encoding='utf-8-sig') as f:
        lines = f.readlines()

    with codecs.open(file_path, 'w', encoding='utf-8') as f:
        f.writelines(lines)

# Call this function during initialization to sanitize the CSV file
sanitize_csv_file(settings.CsvPath)

#---------------------------
#   Twitch API - Create Clip
#---------------------------
def get_broadcaster_id(oauth_token, client_id):
    """Fetch broadcaster ID from Twitch API using OAuth token and Client ID."""
    Parent.Log(ScriptName, "get_broadcaster_id called")
    
    if not oauth_token or not client_id:
        logging.error("OAuth token or Client ID is missing.")
        return None
    
    try:
        url = "https://api.twitch.tv/helix/users"
        Parent.Log(ScriptName, "Attempting to fetch user info from: {}".format(url))
        
        # Create HttpWebRequest
        request = HttpWebRequest.Create(url)
        request.Method = "GET"
        request.Headers.Add("Authorization", "Bearer {}".format(oauth_token))
        request.Headers.Add("Client-Id", client_id)
        Parent.Log(ScriptName, "Headers added for user info request")
        
        # Send GET request
        Parent.Log(ScriptName, "Sending GET request to Twitch API...")
        response = request.GetResponse()
        Parent.Log(ScriptName, "Response received")
        
        # Read response using .NET StreamReader
        Parent.Log(ScriptName, "Getting response stream...")
        stream = response.GetResponseStream()
        Parent.Log(ScriptName, "Stream obtained, creating StreamReader...")
        reader = StreamReader(stream, Encoding.UTF8)
        Parent.Log(ScriptName, "StreamReader created, reading response...")
        response_data = reader.ReadToEnd()
        Parent.Log(ScriptName, "Response data read successfully, length: {}".format(len(response_data)))
        Parent.Log(ScriptName, "Closing reader and streams...")
        reader.Close()
        stream.Close()
        response.Close()
        Parent.Log(ScriptName, "Reader and streams closed")
        
        try:
            Parent.Log(ScriptName, "About to access response_data length")
            data_len = len(response_data)
            Parent.Log(ScriptName, "Response data length: {}".format(data_len))
            Parent.Log(ScriptName, "Response data preview: {}".format(response_data[:100] if response_data else "Empty"))
        except Exception as e:
            Parent.Log(ScriptName, "Error previewing response data: {}".format(str(e)))
        
        Parent.Log(ScriptName, "Checking if response_data is not empty...")
        Parent.Log(ScriptName, "Response: {}".format(response_data))
        if response_data:
            user_data = json.loads(response_data)
            Parent.Log(ScriptName, "Parsed user data: {}".format(str(user_data)[:200]))
            
            if "data" in user_data and len(user_data["data"]) > 0:
                broadcaster_id = user_data["data"][0].get("id", "")
                broadcaster_name = user_data["data"][0].get("login", "")
                Parent.Log(ScriptName, "Broadcaster ID retrieved: {}, Name: {}".format(broadcaster_id, broadcaster_name))
                return broadcaster_id
            elif "error" in user_data:
                error_msg = user_data.get("message", user_data.get("error"))
                Parent.Log(ScriptName, "Twitch API error: {}".format(error_msg))
                return None
            else:
                Parent.Log(ScriptName, "Unexpected response format from Twitch API")
                return None
        else:
            Parent.Log(ScriptName, "Empty response from Twitch API")
            return None
            
    except Exception as e:
        Parent.Log(ScriptName, "Error fetching broadcaster ID: {}".format(str(e)))
        import traceback
        Parent.Log(ScriptName, "Traceback: {}".format(traceback.format_exc()))
        return None

def get_twitch_auth():
    """Get Twitch OAuth token and Client ID from settings, then fetch broadcaster ID."""
    Parent.Log(ScriptName, "get_twitch_auth")
    oauth_token = settings.TwitchOAuthToken if hasattr(settings, 'TwitchOAuthToken') else ""
    client_id = settings.TwitchClientId if hasattr(settings, 'TwitchClientId') else ""
    
    if oauth_token and client_id:
        broadcaster_id = get_broadcaster_id(oauth_token, client_id)
        if broadcaster_id:
            Parent.Log(ScriptName, "Successfully retrieved Twitch auth from settings.")
            return oauth_token, broadcaster_id, client_id
        else:
            Parent.Log(ScriptName, "Failed to fetch broadcaster ID from Twitch API.")
            return None, None, None
    else:
        Parent.Log(ScriptName, "Twitch OAuth token or Client ID is missing in settings.")
        return None, None, None

def create_twitch_clip(broadcaster_id, oauth_token, client_id, title="", duration=30):
    """Create a Twitch clip for the broadcaster using the Twitch Helix API."""
    Parent.Log(ScriptName, "create_twitch_clip called with broadcaster_id: {}, title: {}, duration: {}, oauth_token: {}***, client_id: {}***".format(
        broadcaster_id,
        title,
        duration,
        oauth_token[:10] if oauth_token else "", 
        client_id[:10] if client_id else ""
    ))
    
    if not oauth_token or not broadcaster_id or not client_id:
        Parent.Log(ScriptName, "Twitch OAuth token, Broadcaster ID, or Client ID is missing.")
        return None
    
    try:
        # URL encode the title for Unicode support
        import urllib
        encoded_title = urllib.quote(title.encode('utf-8')) if title else ""
        
        # Validate and clamp duration to 5-60 seconds
        duration = max(5, min(60, int(duration)))
        
        # URL with broadcaster_id, title, and duration as query parameters
        url = "https://api.twitch.tv/helix/clips?broadcaster_id={}".format(broadcaster_id)
        if encoded_title:
            url += "&title={}".format(encoded_title)
        url += "&duration={}".format(duration)
        Parent.Log(ScriptName, "Attempting to create clip at URL: {}".format(url))
        
        # Prepare JSON payload without broadcaster_id in body
        data = {"has_delay": False}
        json_data = json.dumps(data)
        Parent.Log(ScriptName, "JSON payload: {}".format(json_data))
        
        # Create HttpWebRequest for POST
        request = HttpWebRequest.Create(url)
        request.Method = "POST"
        request.ContentType = "application/json"
        request.Headers.Add("Authorization", "Bearer {}".format(oauth_token))
        request.Headers.Add("Client-Id", client_id)
        Parent.Log(ScriptName, "Headers added to HttpWebRequest (Authorization, Client-Id, Content-Type)")
        
        # Write JSON data to request stream
        Parent.Log(ScriptName, "Writing JSON payload to request stream...")
        json_bytes = Encoding.UTF8.GetBytes(json_data)
        request.ContentLength = len(json_bytes)
        Parent.Log(ScriptName, "Content-Length set to: {}".format(request.ContentLength))
        
        request_stream = request.GetRequestStream()
        request_stream.Write(json_bytes, 0, len(json_bytes))
        request_stream.Close()
        Parent.Log(ScriptName, "Request body written successfully")
        
        # Send POST request and get response
        Parent.Log(ScriptName, "Sending POST request to Twitch API...")
        try:
            response = request.GetResponse()
        except WebException as we:
            # Handle HTTP error responses (400, 401, etc.)
            Parent.Log(ScriptName, "WebException caught: {}".format(str(we)))
            if we.Response:
                error_response = we.Response
                error_stream = error_response.GetResponseStream()
                error_reader = StreamReader(error_stream, Encoding.UTF8)
                error_data = error_reader.ReadToEnd()
                error_reader.Close()
                error_stream.Close()
                Parent.Log(ScriptName, "Error response: {}".format(error_data))
                
                # Try to parse error JSON
                try:
                    error_json = json.loads(error_data)
                    error_msg = error_json.get("message", error_data)
                    Parent.Log(ScriptName, "Twitch API error: {}".format(error_msg))
                except:
                    Parent.Log(ScriptName, "Twitch API error response: {}".format(error_data))
            return None
        
        Parent.Log(ScriptName, "Response received")
        
        # Read response
        Parent.Log(ScriptName, "Reading response data...")
        response_stream = response.GetResponseStream()
        reader = StreamReader(response_stream, Encoding.UTF8)
        response_data = reader.ReadToEnd()
        reader.Close()
        response_stream.Close()
        response.Close()
        Parent.Log(ScriptName, "Response data read successfully")
        Parent.Log(ScriptName, "Response received: {}".format(response_data[:300] if response_data else "Empty"))
        
        if response_data:
            clip_data = json.loads(response_data)
            Parent.Log(ScriptName, "Parsed clip response: {}".format(str(clip_data)[:200]))
            
            if "data" in clip_data and len(clip_data["data"]) > 0:
                clip_url = clip_data["data"][0].get("edit_url", "")
                Parent.Log(ScriptName, "Clip created successfully. URL: {}".format(clip_url))
                return clip_url
            elif "error" in clip_data:
                error_msg = clip_data.get("message", clip_data.get("error"))
                Parent.Log(ScriptName, "Twitch API error: {}".format(error_msg))
                return None
            else:
                Parent.Log(ScriptName, "Unexpected response format from Twitch API")
                return None
        else:
            Parent.Log(ScriptName, "Empty response from Twitch API")
            return None
            
    except Exception as e:
        Parent.Log(ScriptName, "Error creating Twitch clip: {}".format(str(e)))
        import traceback
        Parent.Log(ScriptName, "Traceback: {}".format(traceback.format_exc()))
        return None

#---------------------------
#   [Required] Execute Data / Process messages
#---------------------------
# Ensure all data is sanitized before writing to the CSV file
def sanitize_data(data):
    return data.replace("\n", " ").replace("\r", " ")

def ensure_csv_header(csv_path):
    # Init() writes the header, but it only runs on script (re)load. If the CSV
    # is deleted or emptied while the bot is running, Execute()'s append-mode
    # write would recreate it without a header. Confirm (and repair) it here so
    # every write path keeps the header on the first line.
    header = ["Timestamp", "Username", "Quote", "Clip"]
    # Missing or empty -> (re)create with just the header.
    if not os.path.exists(csv_path) or os.path.getsize(csv_path) == 0:
        with codecs.open(csv_path, mode="w", encoding="utf-8") as csvfile:
            csv.writer(csvfile, lineterminator="\n").writerow(header)
        return
    # Non-empty -> if the first line isn't the header, the file is headerless
    # data; prepend the header once. (A data row starts with a timestamp, never
    # "Timestamp", so this never misfires on a correct file.)
    with codecs.open(csv_path, mode="r", encoding="utf-8-sig") as csvfile:
        first_fields = next(csv.reader([csvfile.readline()]), [])
    if first_fields == header:
        return
    with codecs.open(csv_path, mode="r", encoding="utf-8-sig") as csvfile:
        body = csvfile.read()
    with codecs.open(csv_path, mode="w", encoding="utf-8") as csvfile:
        csv.writer(csvfile, lineterminator="\n").writerow(header)
        csvfile.write(body)

# Update Execute to write data to CSV file
def Execute(data):
    if not data.IsChatMessage():
        return

    message = data.Message.strip()
    username = data.User
    broadcaster_name = str(Parent.GetChannelName())
    Parent.Log(ScriptName, "[EXECUTE] Message: '{}', User: '{}', Channel: '{}'".format(message, username, broadcaster_name))

    command_name = settings.CommandName if hasattr(settings, 'CommandName') else "!名言"

    if message.lower().startswith(command_name.lower()):
        quote = sanitize_data(message[len(command_name):].strip())
        if quote:
            timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            current_date = datetime.now().strftime("%Y/%m/%d") # Format date as YYYY/MM/DD
            
            # Initialize clip_url
            clip_url = ""
            
            # Create Twitch clip if enabled
            Parent.Log(ScriptName, "Checking EnableClipCreation: {} (type: {})".format(settings.EnableClipCreation, type(settings.EnableClipCreation)))
            if settings.EnableClipCreation:
                Parent.Log(ScriptName, "EnableClipCreation is enabled, attempting to create clip...")
                oauth_token, broadcaster_id, client_id = get_twitch_auth()
                Parent.Log(ScriptName, "Retrieved auth - oauth_token: {}, broadcaster_id: {}, client_id: {}".format(
                    "***" if oauth_token else "None", 
                    broadcaster_id, 
                    "***" if client_id else "None"
                ))
                if oauth_token and broadcaster_id and client_id:
                    clip_duration = settings.ClipDuration if hasattr(settings, 'ClipDuration') else 30
                    clip_url = create_twitch_clip(broadcaster_id, oauth_token, client_id, quote, clip_duration)
                    if clip_url:
                        Parent.Log(ScriptName, "Clip created successfully: {}".format(clip_url))
                    else:
                        Parent.Log(ScriptName, "Failed to create clip.")
                else:
                    Parent.Log(ScriptName, "Missing OAuth token, Broadcaster ID, or Client ID")
            else:
                Parent.Log(ScriptName, "EnableClipCreation is disabled, skipping clip creation")
            
            # Write to CSV with clip URL (or empty string if no clip)
            csv_path = settings.CsvPath
            ensure_csv_header(csv_path)  # Make sure the header row exists first
            with codecs.open(csv_path, mode="a", encoding="utf-8") as csvfile:
                writer = csv.writer(csvfile, lineterminator="\n")
                writer.writerow([timestamp, sanitize_data(username), quote, clip_url if clip_url else ""])
            
            # Format custom message with all placeholders
            try:
                custom_message = settings.CustomMessage.format(
                    quote=quote,
                    date=current_date,
                    streamer_name=broadcaster_name,
                    clip_url=clip_url if clip_url else ""
                )
            except KeyError as ke:
                Parent.Log(ScriptName, "Error formatting message: unknown placeholder {}".format(str(ke)))
                custom_message = settings.CustomMessage.format(
                    quote=quote,
                    date=current_date,
                    streamer_name=broadcaster_name,
                    clip_url=""
                )
            
            Parent.SendStreamMessage(custom_message)

#---------------------------
#   [Required] Tick method (Gets called during every iteration even when there is no incoming data)
#---------------------------
def Tick():
    return

#---------------------------
#   [Optional] Save Settings (Called when settings are updated)
#---------------------------
# Ensure SaveSettings updates both UI_Config.json and save_quotes_settings.json

def SaveSettings():
    global settings
    uiConfigPath = os.path.join(os.path.dirname(__file__), "UI_Config.json")
    try:
        with codecs.open(uiConfigPath, encoding="utf-8-sig", mode="r") as f:
            uiConfig = json.load(f)
        # Update settings from UI_Config.json
        settings.CsvPath = uiConfig["CsvPath"].get("value", defaultCsvPath)
        settings.CommandName = uiConfig["CommandName"].get("value", settings.CommandName)
        settings.CustomMessage = uiConfig["CustomMessage"].get("value", settings.CustomMessage)
        settings.EnableClipCreation = uiConfig["EnableClipCreation"].get("value", "false").lower() == "true"
        try:
            settings.ClipDuration = int(uiConfig["ClipDuration"].get("value", 30))
        except:
            settings.ClipDuration = 30
        settings.TwitchOAuthToken = uiConfig["TwitchOAuthToken"].get("value", "")
        settings.TwitchClientId = uiConfig["TwitchClientId"].get("value", "")
        Parent.Log(ScriptName, "SaveSettings - EnableClipCreation updated to: {}".format(settings.EnableClipCreation))
    except Exception as e:
        Parent.Log(ScriptName, "Failed to read UI_Config.json: {}".format(str(e)))

    # Save updated settings to save_quotes_settings.json
    settings.Save(settingsFile)
    Parent.Log(ScriptName, "SaveSettings - Settings saved to file")

    try:
        # Update UI_Config.json with the latest settings values
        uiConfig["CsvPath"]["value"] = settings.CsvPath
        uiConfig["CommandName"]["value"] = settings.CommandName
        uiConfig["CustomMessage"]["value"] = settings.CustomMessage
        uiConfig["EnableClipCreation"]["value"] = str(settings.EnableClipCreation).lower()
        uiConfig["ClipDuration"]["value"] = str(settings.ClipDuration)
        uiConfig["TwitchOAuthToken"]["value"] = settings.TwitchOAuthToken
        uiConfig["TwitchClientId"]["value"] = settings.TwitchClientId
        with codecs.open(uiConfigPath, encoding="utf-8-sig", mode="w+") as f:
            json.dump(uiConfig, f, indent=4)
    except Exception as e:
        Parent.Log(ScriptName, "Failed to update UI_Config.json: {}".format(str(e)))

#---------------------------
#   [Optional] Reload Settings (Called when settings are updated)
#---------------------------
# Add logging to ReloadSettings to confirm it is called

def ReloadSettings(jsonData):
    global settings
    Parent.Log(ScriptName, "Reload Settings called.")  # Log when ReloadSettings is called
    settings.Reload(jsonData)  # Reload settings from the provided JSON data
    settings.Save(settingsFile)  # Save the updated settings to the settings file
    updateUi()  # Update the UI to reflect the new settings
    Parent.Log(ScriptName, "Settings reloaded and saved.")

# Add updateUi function

def updateUi():
    uiConfigPath = os.path.join(os.path.dirname(__file__), "UI_Config.json")
    try:
        with codecs.open(uiConfigPath, encoding="utf-8-sig", mode="r") as f:
            uiConfig = json.load(f)
        uiConfig["CsvPath"]["value"] = ensure_absolute_path(settings.CsvPath)
        uiConfig["CommandName"]["value"] = settings.CommandName
        uiConfig["CustomMessage"]["value"] = settings.CustomMessage
        uiConfig["EnableClipCreation"]["value"] = str(settings.EnableClipCreation).lower()
        uiConfig["ClipDuration"]["value"] = str(settings.ClipDuration)
        uiConfig["TwitchOAuthToken"]["value"] = settings.TwitchOAuthToken
        uiConfig["TwitchClientId"]["value"] = settings.TwitchClientId
        with codecs.open(uiConfigPath, encoding="utf-8-sig", mode="w+") as f:
            json.dump(uiConfig, f, indent=4)
    except Exception as e:
        Parent.Log(ScriptName, "Failed to update UI: {}".format(str(e)))

#---------------------------
#   [Button] Open Token Generator
#---------------------------
def OpenTokenGenerator():
    """Opens the Twitch Token Generator website in the default browser."""
    try:
        os.startfile("https://twitchtokengenerator.com/")
        Parent.Log(ScriptName, "Opening Twitch Token Generator in browser...")
    except Exception as e:
        Parent.Log(ScriptName, "Failed to open Token Generator: {}".format(str(e)))