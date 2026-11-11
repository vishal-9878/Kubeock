cask "dctl" do
  arch arm: "arm64", intel: "x86_64"

  version "0.4.24"
  sha256 arm:   "8885720b813cfa1bfcfc65e8e7c4ba7a03139b1e81e9987226fd6be12f883caf",
         intel: "15449f8a02c7ffa1ccd714cf4267af054c523edee3b53ce9c70dda6177df7c06"

  url "https://github.com/vishal-9878/dctl/releases/download/v#{version}/dctl-#{version}-macos-#{arch}.pkg"
  name "dctl"
  desc "Agentless desktop app for Docker and PM2 on many servers, over SSH"
  homepage "https://github.com/vishal-9878/dctl"

  livecheck do
    url :url
    strategy :github_latest
  end

  pkg "dctl-#{version}-macos-#{arch}.pkg"

  uninstall pkgutil: "io.github.vishal-9878.dctl",
            delete:  [
              "/Applications/dctl.app",
              "/usr/local/bin/dctl",
              "/usr/local/bin/dctl-ui",
              "/usr/local/lib/dctl",
            ]

  zap trash: [
    "~/.cache/dctl",
    "~/.config/dctl",
  ]
end
