// The owner's save folder as a .zip (savezip.cpp)
#pragma once
#include <string>

// folder: a <DISC>NNN save folder holding PARAM.SFO; disc: the disc's ID it must belong to (empty: taken from the folder's
// name, and set). zip: the archive holding that folder. false: why holds the program's message ("@qs_save_...|...").
// CheckSave: the same checks, nothing read further (QUICK SETUP says at once whether the folder is right)
bool CheckSave(std::string folder, std::string& disc, std::string& why);
bool ZipSave(std::string folder, std::string& disc, std::string& zip, std::string& why);
// the owner's custom maps for the server (the agent's maps-add): the map folders in `path` (or the maps' own .zip files, as a pack holds
// them) as one .zip, nothing else of that folder; a .zip or .tar.gz given is sent as it is. 128 MB at most
bool PackMaps(std::string path, std::string& pack, std::string& why);
